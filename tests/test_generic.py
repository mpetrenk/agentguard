"""Domain-neutral behavior: config, ontology handling, safety rules, and a check that no domain content is in code."""
import json
import re
from pathlib import Path

import pytest

from agentguard.core.errors import ConfigError, GuardError
from agentguard.core.ontology import Ontology
from agentguard.core.project import Project
from agentguard.core.statements import load_statements
from agentguard.core.tools import Tools
from agentguard.core.types import Facts
from agentguard.modules.arc.reasoning import ReasoningModule
from agentguard.modules.arc.engine.schema import PolicyModel, Rule, Variable

from .conftest import CODE, EMULATOR, FIX


def write(tmp_path: Path, ttl: str) -> Path:
    p = tmp_path / "o.ttl"
    p.write_text("@prefix : <http://t.example/#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n"
                 "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n" + ttl)
    return p


# ---------------------------------------------------------------- no hardcoding
def test_no_domain_terms_in_code():
    terms = set()
    for name in ("retail", "bi", "clinic"):
        p = Project.load(FIX / name)
        o = Ontology(p.ontology_paths, p.cfg["facts"])
        t = json.loads(p.tools_path.read_text())
        terms |= set(o.classes_all) | set(o.data_props_all) | set(o.object_props_all) | set(o.entity_names())
        terms |= set(t["tools"]) | set(t["resource_types"]) | {v["name"] for v in p.cfg["reasoning"]["outputs"]}
    # generic English words that also happen to be names in an example ontology
    allowed = {"certified", "contains", "role", "item", "Person", "Table", "Column", "Dataset", "Order"}
    terms = {t for t in terms if len(t) > 3 and t not in allowed}
    hits = []
    for f in [*CODE.rglob("*.py"), *EMULATOR.rglob("*.py")]:
        for n, line in enumerate(f.read_text().splitlines(), 1):
            hits += [f"{f.name}:{n} {t}" for t in terms if re.search(rf"\b{re.escape(t)}\b", line)]
    assert not hits, hits


# ---------------------------------------------------------------- project config
def test_minimal_project_uses_defaults(tmp_path):
    (tmp_path / "agentguard.json").write_text("{}")
    p = Project.load(tmp_path)
    assert p.cfg["facts"]["profile"] == "owl" and p.enabled("actions") and p.name == tmp_path.name


def test_unknown_setting_is_rejected(tmp_path):
    (tmp_path / "agentguard.json").write_text(json.dumps({"facts": {"profle": "owl"}}))
    with pytest.raises(ConfigError, match="profle"):
        Project.load(tmp_path)


# ---------------------------------------------------------------- ontology handling
def test_owl_vocabulary_is_not_read_as_domain_properties():
    o = Ontology([FIX / "bi" / "ontology.ttl"])
    assert "onProperty" not in o.object_props_all and "someValuesFrom" not in o.object_props_all
    assert "PIITable" in o.classes


def test_class_name_clash_is_rejected(tmp_path):
    p = write(tmp_path, "@prefix b: <http://other.example/#> .\n:A a owl:Class . b:A a owl:Class .\n")
    with pytest.raises(ConfigError, match="clash"):
        Ontology([p])


def test_ambiguous_entity_names_need_full_iri(tmp_path):
    p = write(tmp_path, "@prefix b: <http://other.example/#> .\n:C a owl:Class . :x a :C . b:x a :C .\n")
    o = Ontology([p])
    with pytest.raises(GuardError, match="ambiguous"):
        o.resolve("x")
    assert o.resolve("http://other.example/#x") == "http://other.example/#x"


def test_multi_valued_property_is_not_a_scalar(tmp_path):
    p = write(tmp_path, ':C a owl:Class . :v rdfs:range xsd:integer . :x a :C ; :v 1, 2 . :y a :C ; :v 3 .\n')
    o = Ontology([p])
    single, multi = o.data_values(o.resolve("x"))
    assert "v" not in single and multi["v"] == [1, 2]
    assert o.data_values(o.resolve("y"))[0] == {"v": 3}


def test_axioms_from_subclass_equivalence_disjointness(tmp_path):
    p = write(tmp_path, ":A a owl:Class . :B a owl:Class ; rdfs:subClassOf :A . :C owl:equivalentClass :A . :D owl:disjointWith :A .\n")
    smt = {r.smt for r in Ontology([p]).axiom_rules()}
    assert {"(=> is_B is_A)", "(= is_C is_A)", "(not (and is_D is_A))"} <= smt


def test_policy_documents_in_any_format(tmp_path):
    (tmp_path / "a.md").write_text("# Title\n\n- First rule applies to everyone here.\n1. No refunds. Third rule follows it.\n")
    (tmp_path / "b.txt").write_text("Heading\nA plain sentence.\n")
    s = load_statements([tmp_path / "a.md", tmp_path / "b.txt"])
    assert s == ["First rule applies to everyone here.", "No refunds.", "Third rule follows it.", "A plain sentence."]


# ---------------------------------------------------------------- tool catalog safety
def _tools(tmp_path, tool):
    p = tmp_path / "tools.json"
    p.write_text(json.dumps({"principal": {"attributes": {}}, "resource_types": {"R": {"attributes": []}}, "tools": {"t": tool}}))
    return p


def test_claim_cannot_interpolate_string_args(tmp_path):
    p = _tools(tmp_path, {"resource_type": "R", "resource_arg": "x", "args": {"x": "entity", "s": "string"},
                          "entitlements": [{"claim": "(= v {s})", "subject_arg": "x"}]})
    with pytest.raises(ConfigError, match="int or bool"):
        Tools.load(p)


def test_unknown_arg_kind_is_rejected(tmp_path):
    with pytest.raises(ConfigError, match="unknown kind"):
        Tools.load(_tools(tmp_path, {"resource_type": "R", "resource_arg": "x", "args": {"x": "blob"}}))


def test_ids_with_quotes_are_rejected():
    from agentguard.core.tools import cedar_quote
    with pytest.raises(GuardError):
        cedar_quote('a" || true || "')


# ---------------------------------------------------------------- facts semantics
def test_sensitive_classes_never_become_absent_without_proof():
    f = Facts("e", "iri", not_derived=["S", "T"], refuted=["R"], closed_world=True, sensitive=["S"])
    assert set(f.absent()) == {"R", "T"}
    assert Facts("e", "iri", not_derived=["T"], refuted=["R"], closed_world=False).absent() == ["R"]


# ---------------------------------------------------------------- Cedar build safety
def test_negated_class_membership_is_rejected(app):
    a = app("bi")
    errs = a.actions._check([{"text": 'permit (principal, action, resource) when { !(resource in Class::"PIITable") };'}])
    assert any("provenAbsentClasses" in e for e in errs)


# ---------------------------------------------------------------- compile drift detection
def test_compilation_drift_is_detected():
    vs = [Variable("ok", "bool"), Variable("price", "real"), Variable("out", "real")]
    strict = PolicyModel(vs, [Rule("R1", "(= out (ite ok price 0.0))", [])])
    loose = PolicyModel(vs, [Rule("R1", "(= out price)", [])])
    same = PolicyModel(vs, [Rule("R1", "(= out (ite (not ok) 0.0 price))", [])])
    assert ReasoningModule._disagreement(strict, same, ["out"]) is None
    d = ReasoningModule._disagreement(strict, loose, ["ok", "price", "out"])
    assert d and d["scenario"]["ok"] == "False"
