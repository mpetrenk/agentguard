"""End to end on three unrelated domains, using the same code and each project's frozen build."""
import json

import pytest

from agentguard.core.errors import GuardError

from .conftest import FIX, FakeLLM


def cases(name):
    return [(name, c) for c in json.loads((FIX / name / "cases.json").read_text())]


@pytest.mark.parametrize("name,case", cases("retail") + cases("bi") + cases("clinic") + cases("rooms"),
                         ids=lambda x: x["label"][:60] if isinstance(x, dict) else x)
def test_action_cases(app, name, case):
    a = app(name)
    if case["expect"] == "ERROR":
        with pytest.raises(GuardError):
            a.check_action(case["tool"], case["args"], case["principal"])
    else:
        assert a.check_action(case["tool"], case["args"], case["principal"])["decision"] == case["expect"]


def test_owl_restriction_is_certified_not_guessed(app):
    a = app("bi")
    f = a.get_facts("customers")
    assert "PIITable" in f.entailed and f.evidence["PIITable"].cert_sha256  # via owl:someValuesFrom
    assert "PIITable" in a.get_facts("sales").not_derived                    # not a proof of absence


def test_second_entity_reaches_cedar(app):
    # The allergy rule must depend on the medication, not only on the patient.
    a = app("clinic")
    doc = {"id": "a1", "role": "clinician", "clinicianId": "drSmith"}
    assert a.check_action("prescribe", {"patient": "p2", "medication": "amoxicillin", "dailyMg": 200}, doc)["decision"] == "DENY"
    assert a.check_action("prescribe", {"patient": "p2", "medication": "morphine", "dailyMg": 200}, doc)["decision"] == "ALLOW"


def test_list_resource_needs_every_entity_allowed(app):
    a = app("bi")
    r = a.check_action("run_query", {"tables": ["sales", "customers"], "sql": "x"}, {"id": "a1", "role": "analyst", "team": "finance"})
    assert r["decision"] == "DENY"
    assert {x["resource"]: x["decision"] for x in r["cedar"]["per_resource"]} == {"sales": "ALLOW", "customers": "DENY"}


def test_decision_carries_evidence(app):
    a = app("retail")
    r = a.check_action("issue_refund", {"item": "item1", "amount": 180}, {"id": "a1", "role": "manager", "sessionCustomer": "cust1"})
    assert r["decision"] == "ALLOW"
    assert r["cedar"]["per_resource"][0]["policies"][0]["sources"]
    assert r["entitlements"][0]["finding"] == "VALID" and r["entitlements"][0]["rules"]
    assert r["facts"]["item1"]["certificates"]
    assert (a.p.build_dir / "audit.jsonl").read_text().count("\n") == 1


def test_fails_closed_without_leanrdf(project):
    from agentguard.app import App
    a = App(project("retail"))
    a.facts.binary = "/nonexistent/leanrdf-demo"
    a.facts._cache.clear()
    r = a.check_action("issue_refund", {"item": "item1", "amount": 180}, {"id": "a1", "role": "manager", "sessionCustomer": "cust1"})
    assert r["decision"] == "DENY" and r["degraded"]


@pytest.mark.parametrize("name,subject,reply,expect", [
    ("retail", "item1", {"premises": [], "claims": ["(= refundAmount 180.0)"]}, "VALID"),
    ("retail", "item1", {"premises": [], "claims": ["(= refundAmount 200.0)"]}, "INVALID"),
    ("retail", "item1", {"premises": ["(= daysSinceDelivery 50)"], "claims": ["canReturn"]}, "CONFLICTS_WITH_RECORDS"),
    ("clinic", "p2", {"premises": [], "claims": ["(= maxDoseMg 250)"]}, "VALID"),
    ("clinic", None, {"premises": ["(= ageYears 30)", "(= weightKg 50)"], "claims": ["(= maxDoseMg 2000)"]}, "VALID"),
    ("bi", "sales", {"premises": [], "claims": ["withinScanLimit"]}, "VALID"),
])
def test_answer_checks(app, name, subject, reply, expect):
    a = app(name, llm=FakeLLM({**reply, "unmodeled": []}))
    assert a.check_answer("q", "a", subject, models=["m"])["finding"] == expect


def test_leanrdf_binary_runs_cold(app):
    """Not from the cache: one real OWL-profile query through the verified checker."""
    a = app("clinic")
    a.facts._cache.clear()
    r = a.entails("p2", "PenicillinAllergic")
    assert r["status"] == "ENTAILED" and r["profile"] == "owl" and r["cert_sha256"]
