"""Stage 1 (offline): natural-language policy -> policy model, with vetting aids.

The LLM proposes variables and SMT-LIB rules and cites statement ids. Code, not
the LLM, copies the source text, parses every rule with Z3, and checks the rules
are jointly satisfiable. Parse or consistency errors are fed back for repair.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from z3 import Bool, Solver, unsat

from .llm import LLM
from .schema import CTORS, NAME_RE, PolicyModel, Rule, Variable

SYSTEM = """You formalize a natural-language policy into logic for an SMT solver.
Return JSON: {"variables":[{"name","type","description"}],
              "rules":[{"smt","sources"}]}
- type is one of bool, int, real. Use real for money. Model enumerations as bool variables.
- name matches [A-Za-z][A-Za-z0-9_]*. Describe each variable so a different reader
  could map a sentence of the policy or of a user's message onto it.
- Each rule is ONE complete SMT-LIB boolean term over the declared variables, INCLUDING its conditions,
  with no declarations and no (assert ...) wrapper. A conditional rule is written (=> condition consequence).
  Each rule object has exactly two fields, "smt" and "sources". Do not add any other field. Allowed: and or not => = ite + - * / < <= > >=
  true false, numerals and decimals. Example: (=> (and p q) (= total (* 0.1 base)))
- Prefer definitional biconditionals or full case splits so outcomes are determined,
  e.g. (= outcome (and ...)). Do not invent rules the policy does not state.
- sources is the list of statement ids (like "S2") the rule is grounded in.
- Include variables for every quantity or condition a question or an answer about this policy might mention."""


@dataclass
class CompileReport:
    coverage: float
    uncovered: list[str]
    unused_variables: list[str]
    issues: list[str] = field(default_factory=list)  # unresolved errors after repairs


def segment(text: str) -> list[str]:
    parts: list[str] = []
    for line in text.splitlines():
        line = re.sub(r"^\s*(\d+[.)]|[-*])\s*", "", line).strip()
        parts += [s.strip() for s in re.split(r"(?<=[.!?])\s+", line) if s.strip()]
    return [p for p in parts if len(p.split()) >= 4]


def consistency_errors(pm: PolicyModel) -> list[str]:
    """Joint satisfiability of all rules; on conflict, name the rules and sources involved."""
    s = Solver()
    s.set(unsat_core=True)
    for r in pm.rules:
        s.assert_and_track(pm.parse(r.smt), Bool(f"rule_{r.id}"))
    if s.check() != unsat:
        return []
    core = {str(c) for c in s.unsat_core()}
    bad = [r for r in pm.rules if f"rule_{r.id}" in core]
    return ["rules are jointly unsatisfiable (policy contradiction or bad translation): "
            + "; ".join(f"{r.id} {r.smt} <- {r.sources}" for r in bad)]


def _build(data: dict, statements: list[str],
           fixed: list[Variable] | None = None) -> tuple[PolicyModel | None, list[str]]:
    errors: list[str] = []
    variables: list[Variable] = list(fixed or [])
    fixed_types = {v.name: v.type for v in variables}
    seen: set[str] = set(fixed_types)
    for v in data.get("variables", []):
        name, typ = str(v.get("name", "")), str(v.get("type", "")).lower()
        if name in fixed_types:  # ontology-backed variables are not the LLM's to redefine
            if typ != fixed_types[name]:
                errors.append(f"variable {name} is fixed with type {fixed_types[name]}, not {typ}")
            continue
        if not NAME_RE.match(name) or typ not in CTORS or name in seen:
            errors.append(f"bad or duplicate variable: {v}")
            continue
        seen.add(name)
        variables.append(Variable(name, typ, str(v.get("description", ""))))

    pm = PolicyModel(variables, [], statements)
    for i, r in enumerate(data.get("rules", []), 1):
        extra = set(r) - {"smt", "sources"}
        if extra:  # never drop part of a rule silently: an extra "condition" field would vanish
            errors.append(f"rule {i} has fields {sorted(extra)}; put the whole rule, conditions included, in "
                          f"'smt' as one term such as (=> condition consequence), and use only 'smt' and 'sources'")
            continue
        smt = str(r.get("smt", "")).strip()
        ids = [s for s in r.get("sources", []) if re.fullmatch(r"S\d+", str(s))]
        idx = [int(s[1:]) - 1 for s in ids]
        if not idx or any(not 0 <= j < len(statements) for j in idx):
            errors.append(f"rule {i} cites no valid statement ids: {r.get('sources')}")
            continue
        try:
            pm.parse(smt)
        except ValueError as e:
            errors.append(f"rule {i}: {e}")
            continue
        pm.rules.append(Rule(f"R{len(pm.rules) + 1}", smt, [statements[j] for j in idx]))
    if not pm.rules:
        errors.append("no valid rules produced")

    if not errors:
        errors += consistency_errors(pm)
    return (pm if pm.rules else None), errors


def compile_policy(text: str, llm: LLM, model: str, max_repairs: int = 2,
                   fixed_variables: list[Variable] | None = None,
                   statements: list[str] | None = None,
                   extra_instructions: str = "",
                   domain_context: str = "") -> tuple[PolicyModel, CompileReport]:
    statements = statements if statements is not None else segment(text)
    numbered = "\n".join(f"S{i}: {s}" for i, s in enumerate(statements, 1))
    fixed_note = ""
    if fixed_variables:
        fixed_note = ("\n\nThese variables are ALREADY DECLARED from the ontology. Use these exact names in rules; "
                      "do not redeclare them. Declare only additional variables you need (computed quantities, outcomes):\n"
                      + "\n".join(f"- {v.name} ({v.type}): {v.description}" for v in fixed_variables))
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"Policy statements:\n{numbered}{fixed_note}"
                                                  + (f"\n\n{extra_instructions}" if extra_instructions else "")
                + (f"\n\nDomain context: {domain_context}" if domain_context else "")}]
    pm, errors = None, ["not started"]
    for _ in range(max_repairs + 1):
        data = llm.json(model, messages)
        pm, errors = _build(data, statements, fixed_variables)
        if not errors:
            break
        messages += [{"role": "assistant", "content": str(data)},
                     {"role": "user", "content": "Fix these problems and return the full JSON again:\n- "
                      + "\n- ".join(errors)}]
    if pm is None:
        raise RuntimeError("policy compilation failed: " + "; ".join(errors))

    cited = {s for r in pm.rules for s in r.sources}
    used_text = " ".join(r.smt for r in pm.rules)
    return pm, CompileReport(
        coverage=len(cited) / len(statements) if statements else 0.0,
        uncovered=[s for s in statements if s not in cited],
        unused_variables=[v.name for v in pm.variables if not re.search(rf"\b{v.name}\b", used_text)],
        issues=errors,
    )
