"""Solver-side tests: no LLM, translations are written by hand."""
from agentguard.modules.arc.engine.schema import PolicyModel, Rule, Variable
from agentguard.modules.arc.engine.verify import evaluate, Translation

PM = PolicyModel(
    variables=[
        Variable("daysSinceDelivery", "int"), Variable("itemOpened", "bool"),
        Variable("itemPrice", "real"), Variable("refund", "real"),
        Variable("canReturn", "bool"),
    ],
    rules=[
        Rule("R1", "(= canReturn (and (<= daysSinceDelivery 30) (not itemOpened)))", ["s1"]),
        Rule("R2", "(=> canReturn (= refund itemPrice))", ["s2"]),
        Rule("R3", "(>= daysSinceDelivery 0)", ["s3"]),
    ],
)


def run(prem, claims, *more):
    ts = [Translation("m1", prem, claims)] + [Translation(f"m{i+2}", p, c) for i, (p, c) in enumerate(more)]
    return evaluate(PM, ts)


def test_valid():
    v = run(["(not itemOpened)", "(= daysSinceDelivery 10)", "(= itemPrice 200.0)"], ["(= refund 200.0)"])
    assert v.finding == "VALID" and {r.id for r in v.rules_used} >= {"R1", "R2"}


def test_invalid():
    v = run(["itemOpened", "(= daysSinceDelivery 10)"], ["canReturn"])
    assert v.finding == "INVALID"


def test_satisfiable_gives_two_scenarios():
    v = run(["(not itemOpened)"], ["canReturn"])
    assert v.finding == "SATISFIABLE" and len(v.scenarios) == 2


def test_impossible_premises():
    v = run(["(= daysSinceDelivery (- 5))"], ["canReturn"])
    assert v.finding == "IMPOSSIBLE"


def test_ambiguous_when_translations_disagree():
    v = run(["(not itemOpened)", "(= daysSinceDelivery 10)"], ["canReturn"],
            (["(not itemOpened)", "(= daysSinceDelivery 90)"], ["canReturn"]))
    assert v.finding == "TRANSLATION_AMBIGUOUS"


def test_equivalent_translations_agree():
    v = run(["(not itemOpened)", "(= daysSinceDelivery 10)"], ["canReturn"],
            (["(= daysSinceDelivery 10)", "(not itemOpened)"], ["(not (not canReturn))"]))
    assert v.finding == "VALID" and v.confidence == 1.0


def test_unparseable_translation_is_dropped_not_trusted():
    v = run(["(not itemOpened)", "(= daysSinceDelivery 10)"], ["canReturn"],
            (["(= nosuchvar 1)"], ["canReturn"]))
    assert v.finding == "VALID" and len(v.dropped) == 1


def test_no_translations():
    v = run(["(= nosuchvar 1)"], ["canReturn"])
    assert v.finding == "NO_TRANSLATIONS"


def test_compile_rejects_extra_rule_fields():
    from agentguard.modules.arc.engine.compile import _build
    from agentguard.modules.arc.engine.schema import Variable
    data = {"variables": [], "rules": [{"smt": "(= out 0)", "condition": "flag", "sources": ["S1"]}]}
    pm, errors = _build(data, ["A statement."], [Variable("out", "int"), Variable("flag", "bool")])
    assert any("condition" in e for e in errors)
