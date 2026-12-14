"""Stage 2 (runtime): validate a question/answer pair against a policy model.

Several LLMs translate the same text into premises and claims over the policy
schema. Code compares the translations with the solver, then checks each
against the rules. Findings follow the names in AWS's documentation; the
semantics here are my reading of them, not AWS's implementation.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from z3 import And, Bool, BoolRef, BoolVal, Not, Solver, is_bool, is_int_value, is_rational_value, sat, unknown, unsat

from .llm import LLM
from .schema import PolicyModel, Rule

TRANSLATE_SYSTEM = """You translate a user question and an assistant answer into logic over a fixed schema.
Return JSON: {"premises":[smt...], "claims":[smt...], "unmodeled":[text...]}
- premises: facts the user states or that the question assumes.
- claims: what the ANSWER asserts or promises. Split into separate atomic claims.
- Each item is ONE SMT-LIB boolean term using ONLY the declared variables. No declarations.
  Allowed: and or not => = ite + - * / < <= > >= true false, numerals, decimals.
- SMT-LIB is prefix notation and every compound term is parenthesized:
  (= amount_a 200.0)   (not flag_b)   (and flag_c (<= count_d 30))   flag_b
  Never write infix (x = 5) or unparenthesized operators (= x 5).
- Translate faithfully. Do not apply the policy, do not fix the answer, do not add facts.
  If the text does not state something, do not assume it, even if it seems likely.
- "unmodeled" is ONLY for statements that no premise or claim captures because no declared
  variable can express them. Do not list anything you already translated."""

VALID, INVALID, SATISFIABLE, IMPOSSIBLE = "VALID", "INVALID", "SATISFIABLE", "IMPOSSIBLE"
AMBIGUOUS, TOO_COMPLEX, NO_TRANSLATIONS = "TRANSLATION_AMBIGUOUS", "TOO_COMPLEX", "NO_TRANSLATIONS"
CONFLICTS_WITH_RECORDS = "CONFLICTS_WITH_RECORDS"  # extension: stated facts contradict trusted records


@dataclass
class Translation:
    model: str
    premises: list[str]
    claims: list[str]
    unmodeled: list[str] = field(default_factory=list)


@dataclass
class Verdict:
    finding: str
    per_translation: dict[str, str]          # model -> finding
    confidence: float                        # share of translations equivalent to the largest group
    rules_used: list[Rule] = field(default_factory=list)
    scenarios: list[dict] = field(default_factory=list)  # for SATISFIABLE: claim true / claim false
    unmodeled: list[str] = field(default_factory=list)   # scope gaps: not checked at all
    dropped: list[str] = field(default_factory=list)     # translations that failed to parse
    claim_findings: dict[str, str] = field(default_factory=dict)


def _fmt(v):
    if is_bool(v):
        return str(v)
    if is_int_value(v):
        return v.as_long()
    if is_rational_value(v):
        return round(v.numerator_as_long() / v.denominator_as_long(), 6)
    return str(v)


def solve(pm: PolicyModel, extra: list[BoolRef], timeout_ms: int):
    s = Solver()
    s.set(timeout=timeout_ms)
    s.set(unsat_core=True)
    for r in pm.rules:
        s.assert_and_track(pm.parse(r.smt), Bool(f"rule_{r.id}"))
    for e in extra:
        s.add(e)
    return s, s.check()


def core(pm: PolicyModel, s: Solver) -> list[Rule]:
    names = {str(c) for c in s.unsat_core()}
    return [r for r in pm.rules if f"rule_{r.id}" in names]


def _scenario(pm: PolicyModel, s: Solver) -> dict:
    m = s.model()
    return {n: _fmt(m.eval(v, model_completion=True)) for n, v in pm.z3_vars().items()}


def check(pm: PolicyModel, premises: list[BoolRef], claim: BoolRef, timeout_ms: int = 5000,
          trusted: list[BoolRef] | None = None):
    """Return (finding, rules_used, scenarios) for one conjunction of claims.

    `trusted` premises come from verified records, not from the user's text. If the
    records alone are consistent with the rules but the stated premises contradict
    them, the finding is CONFLICTS_WITH_RECORDS instead of IMPOSSIBLE.
    """
    trusted = trusted or []
    if trusted:
        s0, r0 = solve(pm, trusted, timeout_ms)
        if r0 == unknown:
            return TOO_COMPLEX, [], []
        if r0 == unsat:
            return IMPOSSIBLE, core(pm, s0), []
        _, r1 = solve(pm, [*trusted, *premises], timeout_ms)
        if r1 == unsat:
            return CONFLICTS_WITH_RECORDS, [], []
        premises = [*trusted, *premises]
    s, r = solve(pm, premises, timeout_ms)
    if r == unknown:
        return TOO_COMPLEX, [], []
    if r == unsat:
        return IMPOSSIBLE, core(pm, s), []
    s, r = solve(pm, [*premises, claim], timeout_ms)
    if r == unknown:
        return TOO_COMPLEX, [], []
    if r == unsat:
        return INVALID, core(pm, s), []
    scenario_true = _scenario(pm, s)
    s2, r2 = solve(pm, [*premises, Not(claim)], timeout_ms)
    if r2 == unknown:
        return TOO_COMPLEX, [], []
    if r2 == unsat:
        return VALID, core(pm, s2), []
    return SATISFIABLE, [], [{"claim_holds": scenario_true}, {"claim_fails": _scenario(pm, s2)}]


def _equivalent(pm: PolicyModel, a, b, timeout_ms: int) -> bool:
    """Same meaning under the policy: premises equivalent, and claims equivalent given premises."""
    (pa, ca), (pb, cb) = a, b
    s1, r1 = solve(pm, [Not(pa == pb)], timeout_ms)
    if r1 != unsat:
        return False
    s2, r2 = solve(pm, [pa, Not(ca == cb)], timeout_ms)
    return r2 == unsat


def evaluate(pm: PolicyModel, translations: list[Translation], timeout_ms: int = 5000,
             trusted: list[BoolRef] | None = None) -> Verdict:
    parsed = []  # (model, P, C, per-claim exprs)
    dropped: list[str] = []
    unmodeled: list[str] = []
    for t in translations:
        try:
            prem = [pm.parse(p) for p in t.premises]
            claims = [pm.parse(c) for c in t.claims]
        except ValueError as e:
            dropped.append(f"{t.model}: {e}")
            continue
        if not claims:
            dropped.append(f"{t.model}: no claims")
            continue
        parsed.append((t, And(*prem) if prem else BoolVal(True), And(*claims), prem, claims))
        unmodeled += [u for u in t.unmodeled if u not in unmodeled]

    if not parsed:
        return Verdict(NO_TRANSLATIONS, {}, 0.0, unmodeled=unmodeled, dropped=dropped)

    per: dict[str, str] = {}
    details = {}
    for t, P, C, prem, claims in parsed:
        f, rules, scen = check(pm, prem, C, timeout_ms, trusted)
        per[t.model] = f
        details[t.model] = (f, rules, scen, prem, claims, t)

    # confidence: largest group of mutually equivalent translations
    groups: list[list[str]] = []
    pairs = {t.model: (P, C) for t, P, C, *_ in parsed}
    for name, pc in pairs.items():
        for g in groups:
            if _equivalent(pm, pairs[g[0]], pc, timeout_ms):
                g.append(name)
                break
        else:
            groups.append([name])
    confidence = max(len(g) for g in groups) / len(parsed)

    finding_set = set(per.values())
    if len(finding_set) > 1:
        return Verdict(AMBIGUOUS, per, confidence, unmodeled=unmodeled, dropped=dropped)

    model = max(groups, key=len)[0]
    f, rules, scen, prem, claims, t = details[model]
    claim_findings = {c_smt: check(pm, prem, c, timeout_ms, trusted)[0] for c_smt, c in zip(t.claims, claims)}
    return Verdict(f, per, confidence, rules, scen, unmodeled, dropped, claim_findings)


def translate(pm: PolicyModel, llm: LLM, models: list[str], question: str, answer: str,
              max_repairs: int = 2, domain_context: str = "") -> list[Translation]:
    schema = "\n".join(f"- {v.name} ({v.type}): {v.description}" for v in pm.variables)
    user = (f"Schema:\n{schema}\n\n" + (f"Domain context: {domain_context}\n\n" if domain_context else "")
            + f"Question: {question}\nAnswer: {answer}")
    out = []
    for i, m in enumerate(models):
        messages = [{"role": "system", "content": TRANSLATE_SYSTEM}, {"role": "user", "content": user}]
        d: dict = {}
        for _ in range(max_repairs + 1):
            try:
                d = llm.json(m, messages, temperature=0.0)
            except Exception as e:  # network or JSON failure
                d = {"premises": ["(error"], "claims": [json.dumps(str(e))]}
                break
            errors = []
            for t in [*d.get("premises", []), *d.get("claims", [])]:
                try:
                    pm.parse(str(t))
                except ValueError as e:
                    errors.append(str(e))
            if not errors:
                break
            messages += [{"role": "assistant", "content": json.dumps(d)},
                         {"role": "user", "content": "These items do not parse. Fix them (prefix notation, "
                          "declared variables only) and return the full JSON again:\n- " + "\n- ".join(errors)}]
        out.append(Translation(f"{m}#{i}", [str(x) for x in d.get("premises", [])],
                               [str(x) for x in d.get("claims", [])], [str(x) for x in d.get("unmodeled", [])]))
    return out


# backward-compatible private names
_solve, _core = solve, core
