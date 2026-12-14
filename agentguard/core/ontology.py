"""Load any RDF ontology/graph and derive the vocabulary the three modules share.

Nothing here knows a domain. It derives:
  classes            -> boolean variables `is_<Class>` (reasoning) and Cedar `Class::"<Class>"` parents (actions)
  data properties    -> typed variables (reasoning) and Cedar attributes (actions)
  object properties  -> Cedar string attributes holding the target's id
  subclass / equivalence / disjointness axioms between named classes -> SMT rules
Problems it cannot represent faithfully (name clashes, multi-valued properties, constructs outside the
reasoner's fragment) are reported or rejected. They are never silently misread.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from agentguard.modules.arc.engine.schema import Rule, Variable
from rdflib import OWL, RDF, RDFS, XSD, Graph, Literal, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.util import guess_format

from .errors import ConfigError, GuardError

# Vocabularies that describe structure, not domain content.
VOCAB_NS = tuple(str(n) for n in (RDF, RDFS, OWL, XSD)) + (
    "http://www.w3.org/ns/shacl#", "http://www.w3.org/2004/02/skos/core#", "http://purl.org/dc/",
    "http://www.w3.org/ns/prov#")

XSD_KIND = {XSD.boolean: "bool", XSD.integer: "int", XSD.int: "int", XSD.long: "int", XSD.short: "int",
            XSD.nonNegativeInteger: "int", XSD.positiveInteger: "int", XSD.decimal: "real", XSD.double: "real",
            XSD.float: "real", XSD.string: "string"}

SMT_RESERVED = {"and", "or", "not", "xor", "ite", "distinct", "true", "false", "let", "forall", "exists", "div",
                "mod", "abs", "to_real", "to_int", "is_int", "select", "store", "assert", "Int", "Real", "Bool"}

# OWL constructs outside the OWL 2 RL / EL fragment that the verified checker implements (heuristic list).
OUTSIDE_FRAGMENT = {"minCardinality", "minQualifiedCardinality", "cardinality", "qualifiedCardinality",
                    "disjointUnionOf", "hasSelf", "withRestrictions", "onDatatype", "datatypeComplementOf"}


def local(iri: str) -> str:
    return re.split(r"[#/]", iri.rstrip("/#"))[-1] if iri else iri


def safe_name(name: str) -> str:
    n = re.sub(r"[^A-Za-z0-9_]", "_", name)
    if not n or not n[0].isalpha():
        n = "n_" + n
    return n + "_" if n in SMT_RESERVED else n


def _is_vocab(iri) -> bool:
    return isinstance(iri, URIRef) and str(iri).startswith(VOCAB_NS)


@dataclass
class Prop:
    name: str
    iri: str
    kind: str          # bool | int | real | string | other | entity
    comment: str = ""


class Ontology:
    def __init__(self, paths: list[Path], facts_cfg: dict | None = None):
        cfg = facts_cfg or {}
        self.paths = [Path(p) for p in paths]
        raw = Graph()
        for p in self.paths:
            if not p.exists():
                raise ConfigError(f"ontology file not found: {p}")
            raw.parse(p, format=guess_format(str(p)) or "turtle")
        self.g = to_canonical_graph(raw)  # deterministic blank-node labels, so digests are stable
        lines = sorted(l for l in self.g.serialize(format="nt").splitlines() if l.strip())
        self.nt: bytes = ("\n".join(lines) + "\n").encode()
        self.digest = hashlib.sha256(self.nt).hexdigest()

        self._class_allow = set(cfg["classes"]) if cfg.get("classes") else None
        self._prop_allow = set(cfg["properties"]) if cfg.get("properties") else None
        self._find_classes()
        self._find_properties()
        self._find_individuals()
        self._check_names()

    # ------------------------------------------------------------------ discovery
    def _find_classes(self) -> None:
        found: set[URIRef] = set()
        for t in (RDFS.Class, OWL.Class):
            found |= {s for s in self.g.subjects(RDF.type, t) if isinstance(s, URIRef)}
        for pred in (RDFS.subClassOf, OWL.equivalentClass, OWL.disjointWith):
            for s, o in self.g.subject_objects(pred):
                found |= {x for x in (s, o) if isinstance(x, URIRef)}
        for o in self.g.objects(None, RDF.type):
            if isinstance(o, URIRef) and not _is_vocab(o):
                found.add(o)
        for p in (RDFS.domain, RDFS.range):
            for o in self.g.objects(None, p):
                if isinstance(o, URIRef) and not _is_vocab(o):
                    found.add(o)
        found = {c for c in found if not _is_vocab(c)}
        self._class_iris = found
        self.classes_all: dict[str, URIRef] = {}
        clash: dict[str, list[str]] = {}
        for c in sorted(found):
            n = local(str(c))
            if n in self.classes_all:
                clash.setdefault(n, [str(self.classes_all[n])]).append(str(c))
            self.classes_all[n] = c
        if clash:
            raise ConfigError("class names clash (same local name, different IRIs): "
                              + "; ".join(f"{n}: {v}" for n, v in clash.items()))

    def _find_properties(self) -> None:
        annotation = set(self.g.subjects(RDF.type, OWL.AnnotationProperty))
        self.data_props_all: dict[str, Prop] = {}
        self.object_props_all: dict[str, Prop] = {}
        obj_declared = set(self.g.subjects(RDF.type, OWL.ObjectProperty))
        preds = {p for _, p, _ in self.g if isinstance(p, URIRef) and not _is_vocab(p) and p not in annotation}
        # declared properties with no assertions still count
        for t in (OWL.DatatypeProperty, OWL.ObjectProperty, RDF.Property):
            preds |= {s for s in self.g.subjects(RDF.type, t) if isinstance(s, URIRef) and not _is_vocab(s)}
        for p in sorted(preds):
            name = local(str(p))
            declared = next((o for o in self.g.objects(p, RDFS.range)), None)
            objs = list(self.g.objects(None, p))
            comment = self._comment(p)
            is_obj = (p in obj_declared
                      or (declared is not None and declared not in XSD_KIND and declared not in
                          {RDFS.Literal} and not str(declared).startswith(str(XSD)))
                      or (objs and all(isinstance(o, URIRef) for o in objs)))
            if is_obj:
                prop = Prop(name, str(p), "entity", comment)
                bucket = self.object_props_all
            else:
                kind = XSD_KIND.get(declared) if declared is not None else None
                if kind is None and objs:
                    lit = next((o for o in objs if isinstance(o, Literal)), None)
                    kind = XSD_KIND.get(lit.datatype, "other") if lit is not None and lit.datatype else "string"
                prop = Prop(name, str(p), kind or "other", comment)
                bucket = self.data_props_all
            if name in self.data_props_all or name in self.object_props_all:
                raise ConfigError(f"property names clash (same local name): {name}")
            bucket[name] = prop

    def _find_individuals(self) -> None:
        prop_iris = {URIRef(p.iri) for p in [*self.data_props_all.values(), *self.object_props_all.values()]}
        subs: set[URIRef] = set()
        for p in prop_iris:
            subs |= {s for s in self.g.subjects(p, None) if isinstance(s, URIRef)}
        for c in self._class_iris:
            subs |= {s for s in self.g.subjects(RDF.type, c) if isinstance(s, URIRef)}
        subs -= self._class_iris
        subs -= {s for s in subs if _is_vocab(s)}
        subs -= prop_iris
        self.individuals: dict[str, list[str]] = {}
        for s in sorted(subs):
            self.individuals.setdefault(local(str(s)), []).append(str(s))

    def _check_names(self) -> None:
        seen: dict[str, str] = {}
        for kind, names in (("class", [f"is_{n}" for n in self.classes]), ("property", list(self.data_props))):
            for n in names:
                v = safe_name(n)
                if v in seen and seen[v] != n:
                    raise ConfigError(f"names {seen[v]!r} and {n!r} both map to variable {v!r}; "
                                      "rename one or restrict facts.classes / facts.properties")
                seen[v] = n

    def _comment(self, iri) -> str:
        for pred in (RDFS.comment, RDFS.label):
            v = next((str(o) for o in self.g.objects(iri, pred)), "")
            if v:
                return v
        return ""

    # ------------------------------------------------------------------ exposed vocabulary
    @property
    def classes(self) -> dict[str, URIRef]:
        return {n: i for n, i in self.classes_all.items() if self._class_allow is None or n in self._class_allow}

    @property
    def data_props(self) -> dict[str, Prop]:
        return {n: p for n, p in self.data_props_all.items() if self._prop_allow is None or n in self._prop_allow}

    @property
    def object_props(self) -> dict[str, Prop]:
        return {n: p for n, p in self.object_props_all.items() if self._prop_allow is None or n in self._prop_allow}

    def class_var(self, cls: str) -> str:
        return safe_name(f"is_{cls}")

    def prop_var(self, prop: str) -> str:
        return safe_name(prop)

    def class_of_var(self, var: str) -> str | None:
        return next((c for c in self.classes if self.class_var(c) == var), None)

    # ------------------------------------------------------------------ entities
    def resolve(self, ref: str) -> str:
        """Full IRI, prefix:name, or a local name that is unique among individuals."""
        if not isinstance(ref, str) or not ref:
            raise GuardError("entity reference must be a non-empty string")
        all_iris = {i for v in self.individuals.values() for i in v}
        if ref in all_iris:
            return ref
        if ":" in ref and not ref.startswith("http"):
            prefix, name = ref.split(":", 1)
            ns = dict(self.g.namespaces()).get(prefix)
            if ns and str(ns) + name in all_iris:
                return str(ns) + name
        hits = self.individuals.get(ref, [])
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise GuardError(f"entity name {ref!r} is ambiguous; use one of the full IRIs: {hits}")
        raise GuardError(f"unknown entity {ref!r}")

    def entity_id(self, iri: str) -> str:
        """Short id used in Cedar: local name when unique, else the full IRI."""
        return local(iri) if len(self.individuals.get(local(iri), [])) == 1 else iri

    def entity_names(self) -> list[str]:
        return sorted(self.entity_id(i) for v in self.individuals.values() for i in v)

    # ------------------------------------------------------------------ records
    def data_values(self, iri: str) -> tuple[dict, dict]:
        """(single-valued values, multi-valued properties). Multi-valued ones cannot be a scalar fact."""
        single: dict = {}
        multi: dict = {}
        for name, p in self.data_props.items():
            vals = sorted({o.toPython() for o in self.g.objects(URIRef(iri), URIRef(p.iri))
                           if isinstance(o, Literal)}, key=str)
            if len(vals) == 1:
                v = vals[0]
                single[name] = float(v) if p.kind == "real" else v
            elif len(vals) > 1:
                multi[name] = vals
        return single, multi

    def object_values(self, iri: str) -> tuple[dict, dict]:
        single, multi = {}, {}
        known = {i for v in self.individuals.values() for i in v}
        for name, p in self.object_props.items():
            vals = sorted({self.entity_id(str(o)) if str(o) in known else local(str(o))
                           for o in self.g.objects(URIRef(iri), URIRef(p.iri)) if isinstance(o, URIRef)})
            if len(vals) == 1:
                single[name] = vals[0]
            elif len(vals) > 1:
                multi[name] = vals
        return single, multi

    def asserted_types(self, iri: str) -> list[str]:
        return [local(str(o)) for o in self.g.objects(URIRef(iri), RDF.type) if o in self._class_iris]

    # ------------------------------------------------------------------ for the reasoning module
    def smt_variables(self) -> list[Variable]:
        out = [Variable(self.class_var(c), "bool",
                        f"True if the subject belongs to class {c}" + (f" ({self._comment(i)})" if self._comment(i) else ""))
               for c, i in self.classes.items()]
        out += [Variable(self.prop_var(p.name), p.kind, p.comment or f"property {p.name}")
                for p in self.data_props.values() if p.kind in ("bool", "int", "real")]
        return out

    def axiom_rules(self) -> list[Rule]:
        rules: list[Rule] = []
        names = self.classes
        have = lambda iri: local(str(iri)) in names and names[local(str(iri))] == iri

        def add(smt: str, text: str) -> None:
            rules.append(Rule(f"O{len(rules) + 1}", smt, [f"ontology: {text}"]))

        for sub, sup in sorted(self.g.subject_objects(RDFS.subClassOf)):
            if isinstance(sub, URIRef) and isinstance(sup, URIRef) and have(sub) and have(sup):
                add(f"(=> {self.class_var(local(str(sub)))} {self.class_var(local(str(sup)))})",
                    f"{local(str(sub))} is a subclass of {local(str(sup))}")
        for a, b in sorted(self.g.subject_objects(OWL.equivalentClass)):
            if isinstance(a, URIRef) and isinstance(b, URIRef) and have(a) and have(b):
                add(f"(= {self.class_var(local(str(a)))} {self.class_var(local(str(b)))})",
                    f"{local(str(a))} is equivalent to {local(str(b))}")
        for a, b in sorted(self.g.subject_objects(OWL.disjointWith)):
            if isinstance(a, URIRef) and isinstance(b, URIRef) and have(a) and have(b):
                add(f"(not (and {self.class_var(local(str(a)))} {self.class_var(local(str(b)))}))",
                    f"{local(str(a))} and {local(str(b))} are disjoint")
        return rules

    # ------------------------------------------------------------------ reporting
    def unsupported_constructs(self) -> list[str]:
        """Heuristic: OWL constructs the verified checker's OWL 2 RL/EL rules are not known to cover."""
        used = set()
        for _, p, o in self.g:
            for x in (p, o):
                if isinstance(x, URIRef) and str(x).startswith(str(OWL)) and str(x)[len(str(OWL)):] in OUTSIDE_FRAGMENT:
                    used.add(str(x)[len(str(OWL)):])
        return sorted(used)

    def uses_owl_class_axioms(self) -> bool:
        owl_preds = {OWL.equivalentClass, OWL.intersectionOf, OWL.unionOf, OWL.complementOf, OWL.someValuesFrom,
                     OWL.allValuesFrom, OWL.hasValue, OWL.oneOf, OWL.propertyChainAxiom, OWL.inverseOf,
                     OWL.maxCardinality, OWL.maxQualifiedCardinality, OWL.hasKey}
        owl_types = {OWL.Restriction, OWL.TransitiveProperty, OWL.SymmetricProperty, OWL.FunctionalProperty,
                     OWL.InverseFunctionalProperty}
        return any(True for p in owl_preds for _ in self.g.triples((None, p, None))) or \
            any(True for t in owl_types for _ in self.g.triples((None, RDF.type, t)))

    def summary(self) -> dict:
        return {"classes": len(self.classes_all), "data_properties": len(self.data_props_all),
                "object_properties": len(self.object_props_all),
                "individuals": sum(len(v) for v in self.individuals.values()), "triples": len(self.g),
                "digest": self.digest[:12], "unsupported_constructs": self.unsupported_constructs(),
                "ambiguous_entity_names": sorted(n for n, v in self.individuals.items() if len(v) > 1)}

    def vocabulary_text(self) -> str:
        lines = ["Classes: " + ", ".join(self.classes)]
        lines += [f"Property {p.name} ({p.kind}): {p.comment}" for p in [*self.data_props.values(), *self.object_props.values()]]
        return "\n".join(lines)
