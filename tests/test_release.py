"""Tests for the 0.1 packaging changes: public API, LeanRDF lookup, deny reasons, build checks, Claude hook."""
import asyncio
import json

import pytest

import agentguard
from agentguard import ConfigError, Guard, GuardError
from agentguard.integrations.claude import pre_tool_use_hook
from agentguard.modules.arc.engine.schema import PolicyModel, Rule, Variable
from agentguard.modules.arc.reasoning import ReasoningModule
from agentguard import setup_leanrdf

from .conftest import FIX


# ---------------------------------------------------------------- public API
def test_public_api():
    assert agentguard.__version__ == "0.1.1"
    assert Guard is agentguard.App and issubclass(GuardError, ValueError) and issubclass(ConfigError, ValueError)


# ---------------------------------------------------------------- LeanRDF lookup order
def test_binary_lookup_order(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTGUARD_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LEANRDF_BIN", raising=False)
    monkeypatch.setattr(setup_leanrdf.shutil, "which", lambda _: None)
    assert setup_leanrdf.find_binary() == (None, "not found: run `agentguard setup leanrdf`")

    rec = tmp_path / "bin-recorded"; rec.write_text("")
    (tmp_path / "leanrdf.json").write_text(json.dumps({"binary": str(rec)}))
    assert setup_leanrdf.find_binary()[0] == str(rec)

    monkeypatch.setenv("LEANRDF_BIN", "/env/leanrdf-demo")
    assert setup_leanrdf.find_binary()[0] == "/env/leanrdf-demo"
    assert setup_leanrdf.find_binary("/cfg/leanrdf-demo") == ("/cfg/leanrdf-demo", "facts.binary")


def test_missing_binary_is_reported_with_the_fix(project, monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTGUARD_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("LEANRDF_BIN", raising=False)
    monkeypatch.setattr(setup_leanrdf.shutil, "which", lambda _: None)
    g = Guard(project("retail"))
    rep = g.info()["facts"]
    assert rep["binary_available"] is False and "setup leanrdf" in rep["fix"]
    r = g.check_action("issue_refund", {"item": "item1", "amount": 180},
                       {"id": "a1", "role": "manager", "sessionCustomer": "cust1"})
    assert r["decision"] == "DENY"          # fails closed


# ---------------------------------------------------------------- deny reasons say what the policy computes
def test_deny_reason_includes_policy_value(app):
    r = app("retail").check_action("issue_refund", {"item": "item1", "amount": 200},
                                   {"id": "a1", "role": "manager", "sessionCustomer": "cust1"})
    assert r["decision"] == "DENY"
    assert any("refundAmount = 180" in x for x in r["reasons"]), r["reasons"]


# ---------------------------------------------------------------- build-time checks
def test_data_check_finds_contradiction_and_values(app):
    a = app("retail")
    good = a.reasoning.audit_entity(a.get_facts("item1"))
    assert good["status"] == "OK" and float(good["outputs"]["refundAmount"]) == 180
    a.reasoning.pm.rules.append(Rule("BAD", "(= refundAmount 0.0)", ["test"]))
    bad = a.reasoning.audit_entity(a.get_facts("item1"))
    assert bad["status"] == "CONTRADICTS_DATA" and any(r["id"] == "BAD" for r in bad["rules"])


def test_drift_check_ignores_worlds_the_ontology_rules_out():
    vs = [Variable("is_A", "bool"), Variable("is_B", "bool"), Variable("out", "int")]
    a = PolicyModel(vs, [Rule("R1", "(=> is_B (= out 1))", [])])
    b = PolicyModel(vs, [Rule("R1", "(=> (and is_A is_B) (= out 1))", [])])
    assert ReasoningModule._disagreement(a, b, ["out"]) is not None           # differ when B need not imply A
    axiom = [Rule("O1", "(=> is_B is_A)", [])]                                 # ontology: B is a subclass of A
    assert ReasoningModule._disagreement(a, b, ["out"], axiom) is None


# ---------------------------------------------------------------- Claude Agent SDK hook
class StubGuard:
    def __init__(self, decision):
        self.decision, self.calls = decision, []

    def check_action(self, tool, args, principal):
        self.calls.append((tool, args, principal))
        return {"decision": self.decision, "reasons": ["because"]}


def _run(hook, name="mcp__lib__lend", args=None):
    return asyncio.run(hook({"tool_name": name, "tool_input": args or {"x": 1}}, "id1", None))


def test_claude_hook_allow_deny_and_prefix():
    g = StubGuard("ALLOW")
    hook = pre_tool_use_hook(guard=g, principal=lambda: {"id": "s1"}, tool_prefix="mcp__lib__")
    assert _run(hook) == {}
    assert g.calls == [("lend", {"x": 1}, {"id": "s1"})]

    out = _run(pre_tool_use_hook(guard=StubGuard("DENY"), principal=lambda: {"id": "s1"}))
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "because" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_claude_hook_shadow_mode_never_blocks():
    seen = []
    hook = pre_tool_use_hook(guard=StubGuard("DENY"), principal=lambda: {"id": "s1"}, shadow=True,
                             on_decision=lambda t, a, r: seen.append(r["decision"]))
    assert _run(hook) == {} and seen == ["DENY"]


def test_claude_hook_turns_malformed_calls_into_denials(app):
    g = app("retail")
    hook = pre_tool_use_hook(guard=g, principal=lambda: {"id": "a1", "role": "manager", "sessionCustomer": "cust1"})
    out = _run(hook, "issue_refund", {"item": "item1"})                       # missing amount
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_shipped_files_contain_no_local_paths():
    """Build artifacts and docs must not leak the machine they were built on."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r"/(Users|home)/[A-Za-z0-9._-]+/")
    hits = []
    for d in ("examples", "tests/fixtures", "docs"):
        for f in (root / d).rglob("*"):
            if f.is_file() and f.suffix in {".json", ".md", ".cedar", ".ttl", ".txt", ".sh", ".py"}:
                if pattern.search(f.read_text(errors="ignore")):
                    hits.append(str(f.relative_to(root)))
    assert not hits, hits
