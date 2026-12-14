"""Module 2 (reasoning guardrails, logic): policy rules as SMT, checked by Z3. The ARc simulator.

Build: an LLM drafts SMT rules from the policy documents over a vocabulary taken from the ontology
(class variables, typed property variables) plus any outputs the project declares. Rules are parsed,
checked for joint satisfiability, and tied to the source statements. Ontology class axioms are added.
Runtime:
  check_answer   LLMs translate a question and an answer into premises and claims; Z3 checks them,
                 with the facts module's certified facts as trusted premises.
  entitlement    Z3 checks a claim built from a tool call (e.g. a computed quantity) against the same rules.

Backend seam: `ReasoningBackend` is what the guard calls. Only the local simulator is implemented.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict
from pathlib import Path

from agentguard.modules.arc.engine.compile import compile_policy, consistency_errors
from agentguard.modules.arc.engine.llm import LLM
from agentguard.modules.arc.engine.schema import NAME_RE, PolicyModel, Variable
from agentguard.modules.arc.engine.verify import INVALID, SATISFIABLE, VALID, check, core, evaluate, solve, translate
from z3 import And, BoolVal, Not, Solver, Xor, sat, unsat

from ...core.errors import ConfigError, GuardError
from ...core.ontology import Ontology
from ...core.types import Facts

SCOPE = ("Formalize statements that define conditions, eligibility, limits, quantities or computed outcomes, "
         "i.e. what is true or what a value must be. Do NOT formalize statements that only say which person, "
         "role or agent is permitted or forbidden to perform an action; a separate authorization system handles "
         "those. If no statement qualifies, return an empty rules list.")


def _num(v) -> str:
    return str(float(v)) if isinstance(v, float) else str(v)


class ReasoningModule:
    def __init__(self, onto: Ontology, cfg: dict, llm_cfg: dict, build_dir: Path, llm: LLM | None = None):
        self.o, self.cfg, self.llm_cfg, self.build_dir = onto, cfg, llm_cfg, build_dir
        self._llm = llm
        self.path = build_dir / "policy_model.json"
        self.pm: PolicyModel | None = PolicyModel.from_json(self.path.read_text()) if self.path.exists() else None

    @property
    def llm(self) -> LLM:
        self._llm = self._llm or LLM()
        return self._llm

    # ------------------------------------------------------------------ build
    def _declared_outputs(self) -> list[Variable]:
        out = []
        for v in self.cfg.get("outputs", []):
            if not NAME_RE.match(v.get("name", "")) or v.get("type") not in ("bool", "int", "real"):
                raise ConfigError(f"reasoning.outputs: bad output {v} (needs name and type bool|int|real)")
            out.append(Variable(v["name"], v["type"], v.get("description", "")))
        return out

    def _compile_once(self, statements: list[str], fixed: list[Variable]) -> tuple[PolicyModel, list[str]]:
        try:
            pm, rep = compile_policy("", self.llm, self.llm_cfg["compile_model"], fixed_variables=fixed,
                                     statements=statements, extra_instructions=SCOPE,
                                     domain_context=self.cfg.get("domain_context", ""))
            return pm, rep.issues
        except RuntimeError as e:  # e.g. no rule qualifies: a valid outcome for a pure-authorization corpus
            return PolicyModel(fixed, [], statements), [f"no policy rules compiled ({e})"]

    @staticmethod
    def _disagreement(a: PolicyModel, b: PolicyModel, focus: list[str], background: list | None = None) -> dict | None:
        """None if the two rule sets are logically equivalent (given the background axioms), else a scenario
        where they differ. Background = ontology axioms, so impossible worlds do not count as disagreement."""
        try:
            decls = {**b.z3_vars(), **a.z3_vars()}
            pa = And(*[a.parse(r.smt) for r in a.rules]) if a.rules else BoolVal(True)
            pb_model = PolicyModel(list({v.name: v for v in [*b.variables, *a.variables]}.values()), b.rules)
            pb = And(*[pb_model.parse(r.smt) for r in b.rules]) if b.rules else BoolVal(True)
        except Exception as e:
            return {"error": f"cannot compare the two compilations: {e}"}
        s = Solver()
        s.set(timeout=10000)
        for r in background or []:
            s.add(pb_model.parse(r.smt))
        s.add(Xor(pa, pb))
        r = s.check()
        if r == unsat:
            return None
        if r != sat:
            return {"error": "equivalence check timed out"}
        m = s.model()
        show = [n for n in focus if n in decls] or list(decls)
        return {"scenario": {n: str(m.eval(decls[n], model_completion=True)) for n in show},
                "first_holds": str(m.eval(pa, model_completion=True)), "second_holds": str(m.eval(pb, model_completion=True))}

    def build(self, statements: list[str]) -> dict:
        fixed = self.o.smt_variables() + self._declared_outputs()
        runs = max(1, int(self.cfg.get("compile_runs", 2)))
        pm, issues = self._compile_once(statements, fixed)
        rules_from_llm = len(pm.rules)
        stability: dict = {"runs": runs, "equivalent": None}
        if runs > 1 and pm.rules:
            for i in range(1, runs):
                other, _ = self._compile_once(statements, fixed)
                d = self._disagreement(pm, other, [v.name for v in self._declared_outputs()] + [v.name for v in fixed],
                                       self.o.axiom_rules())
                stability["equivalent"] = d is None
                if d is not None:
                    stability["disagreement"] = d
                    stability["alternative_rules"] = [asdict(r) for r in other.rules]
                    issues.append("two compilations of the same policy text are NOT logically equivalent; a human must "
                                  f"decide which reading is right (see report.reasoning.stability). Example: {d}")
                    break
        pm.rules += self.o.axiom_rules()
        issues += consistency_errors(pm)
        names = {v.name for v in pm.variables}
        fixed_names = {v.name for v in fixed}
        defined = {m for r in pm.rules for m in re.findall(r"^\(=\s+([A-Za-z][A-Za-z0-9_]*)\s", r.smt.strip())}
        unbound = sorted(v.name for v in pm.variables if v.name not in fixed_names and v.name not in defined)
        if unbound:
            issues.append(f"rules use variables that no ontology fact, declared output or rule defines: {unbound}. "
                          "Checks that depend on them can only reach SATISFIABLE; add them to the ontology or outputs")
        missing = [v.name for v in self._declared_outputs() if not any(v.name in r.smt for r in pm.rules)]
        if missing:
            issues.append(f"declared outputs not defined by any rule: {missing}")
        self.path.write_text(pm.to_json())
        self.pm = pm
        return {"rules_from_policy": rules_from_llm, "ontology_axioms": len(pm.rules) - rules_from_llm,
                "variables": len(names), "issues": issues, "stability": stability,
                "cited_statements": sorted({s for r in pm.rules for s in r.sources if not s.startswith("ontology:")})}

    # ------------------------------------------------------------------ facts -> trusted premises
    def trusted(self, f: Facts) -> list:
        assert self.pm is not None
        names = {v.name for v in self.pm.variables}
        smt = [self.o.class_var(c) for c in f.entailed if self.o.class_var(c) in names]
        smt += [f"(not {self.o.class_var(c)})" for c in f.absent() if self.o.class_var(c) in names]
        for k, v in f.values.items():
            var = self.o.prop_var(k)
            if var not in names:
                continue
            if isinstance(v, bool):
                smt.append(var if v else f"(not {var})")
            elif isinstance(v, (int, float)):
                smt.append(f"(= {var} {_num(v)})")
        return [self.pm.parse(x) for x in smt]

    # ------------------------------------------------------------------ runtime
    def entitlement(self, claim_template: str, args: dict, subject: Facts, require: str) -> dict:
        if self.pm is None:
            raise ConfigError("reasoning module not built")
        claim = claim_template.format(**{k: (("true" if v else "false") if isinstance(v, bool) else _num(v))
                                         for k, v in args.items() if isinstance(v, (int, bool))})
        try:
            expr = self.pm.parse(claim)
        except ValueError as e:
            raise ConfigError(f"entitlement claim does not parse against the policy model: {e}")
        finding, rules, scen = check(self.pm, [], expr, trusted=self.trusted(subject))
        passed = finding == require or (require == SATISFIABLE and finding == VALID)
        out = {"claim": claim, "finding": finding, "required": require, "passed": passed,
               "rules": [asdict(r) for r in rules], "scenarios": scen}
        if not passed:
            # Tell the caller what the policy actually computes, so an agent can correct itself.
            used = {o.name for o in self._declared_outputs() if re.search(rf"\b{re.escape(o.name)}\b", claim)}
            if used:
                audit = self.audit_entity(subject)
                out["policy_values"] = {k: v for k, v in audit.get("outputs", {}).items() if k in used}
        return out

    def check_answer(self, question: str, answer: str, subject: Facts | None, models: list[str] | None = None) -> dict:
        if self.pm is None:
            raise ConfigError("reasoning module not built")
        models = models or self.llm_cfg["answer_models"]
        ts = translate(self.pm, self.llm, models, question, answer, domain_context=self.cfg.get("domain_context", ""))
        v = evaluate(self.pm, ts, trusted=self.trusted(subject) if subject else None)
        rec = {VALID: "SERVE", INVALID: "REVISE", "CONFLICTS_WITH_RECORDS": "REVISE"}.get(v.finding, "CLARIFY")
        return {"finding": v.finding, "recommendation": rec, "agreement": v.confidence,
                "per_translation": v.per_translation, "claims": v.claim_findings,
                "rules": [asdict(r) for r in v.rules_used], "scenarios": v.scenarios, "not_checked": v.unmodeled,
                "dropped_translations": v.dropped, "translations": [asdict(t) for t in ts]}

    def audit_entity(self, f: Facts, timeout_ms: int = 5000) -> dict:
        """Run the compiled rules against one entity's own facts (the project's data as a test fixture).
        Returns contradictions (with the rules involved) and the values the rules force for declared outputs."""
        assert self.pm is not None
        trusted = self.trusted(f)
        s, r = solve(self.pm, trusted, timeout_ms)
        if str(r) == "unsat":
            return {"entity": f.entity, "status": "CONTRADICTS_DATA",
                    "rules": [{"id": x.id, "smt": x.smt} for x in core(self.pm, s)]}
        if str(r) != "sat":
            return {"entity": f.entity, "status": "TOO_COMPLEX"}
        outputs, decls = {}, self.pm.z3_vars()
        for o in self._declared_outputs():
            if o.name not in decls:
                continue
            v = s.model().eval(decls[o.name], model_completion=True)
            s2, r2 = solve(self.pm, [*trusted, decls[o.name] != v], timeout_ms)
            outputs[o.name] = str(v) if str(r2) == "unsat" else "not determined"
        return {"entity": f.entity, "status": "OK", "outputs": outputs}

    def rules_view(self) -> list[dict]:
        return [asdict(r) for r in self.pm.rules] if self.pm else []
