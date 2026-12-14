"""Module 1 (reasoning guardrails, facts): certified class membership with LeanRDF.

Untrusted search (Elpi inside leanrdf-demo) proposes; the verified Lean checker accepts or rejects.
For each (entity, class) we ask whether the ontology entails `entity rdf:type Class`:
  ENTAILED  exit 0, certificate accepted: a theorem of the graph under the chosen profile.
  REFUTED   exit 5, checked countermodel: the graph does not entail it under the chosen profile.
  NOT_DERIVED exit 1: the sound rules derived nothing. NOT a proof of absence (the OWL profile has no
            countermodel checker, so this is what non-entailment looks like there).
  UNKNOWN   anything else (inconsistent data, timeout, error). Never cached; callers fail closed.

profile "owl" applies the checker's OWL 2 RL/EL rules (restrictions, equivalence, property chains, ...),
"rdfs" applies RDFS only. REFUTED is "not derivable", not "false". Whether the other modules may treat
it as false is the project's `facts.closed_world` setting, reported in every decision.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

from ...core.ontology import Ontology, local
from ...core.types import ENTAILED, NOT_DERIVED, REFUTED, UNKNOWN, Evidence, Facts

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


class FactsModule:
    def __init__(self, onto: Ontology, cfg: dict, cert_dir: Path, timeout: int = 60):
        self.o, self.cfg = onto, cfg
        from ...setup_leanrdf import find_binary
        found, self.binary_source = find_binary(cfg.get("binary"))
        self.binary = found or ""
        self.profile = cfg.get("profile", "owl")
        self.closed_world = bool(cfg.get("closed_world", True))
        self.sensitive = list(cfg.get("sensitive_classes") or [])
        missing = [c for c in self.sensitive if c not in onto.classes_all]
        if missing:
            from ...core.errors import ConfigError
            raise ConfigError(f"facts.sensitive_classes names classes not in the ontology: {missing}")
        self.cert_dir = cert_dir
        self.cert_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout
        key = f"{onto.digest[:12]}-{self.profile}"
        self._data = cert_dir / f"data-{onto.digest[:12]}.nt"
        if not self._data.exists():
            self._data.write_bytes(onto.nt)
        self._store = cert_dir / f"evidence-{key}.json"
        self._lock = threading.Lock()
        self._cache: dict[tuple[str, str], Evidence] = {}
        if self._store.exists():  # keyed by ontology digest and profile: editing either invalidates it
            for d in json.loads(self._store.read_text()):
                self._cache[(d["entity"], d["cls"])] = Evidence(**d)

    # ------------------------------------------------------------------ status
    def available(self) -> bool:
        return bool(self.binary) and Path(self.binary).exists()

    def save(self) -> None:
        with self._lock:
            self._store.write_text(json.dumps([asdict(e) for e in self._cache.values()], indent=1))

    # ------------------------------------------------------------------ single query
    def entails_type(self, iri: str, cls: str) -> Evidence:
        key = (iri, cls)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        ev = self._run(iri, cls)
        if ev.status != UNKNOWN:
            with self._lock:
                self._cache[key] = ev
        return ev

    def _run(self, iri: str, cls: str) -> Evidence:
        c_iri = str(self.o.classes[cls])
        tag = hashlib.sha256(f"{self.o.digest}{self.profile}{iri}{c_iri}".encode()).hexdigest()[:16]
        cert = self.cert_dir / f"cert-{tag}.json"
        with tempfile.NamedTemporaryFile("w", suffix=".nt", delete=False) as q:
            q.write(f"<{iri}> <{RDF_TYPE}> <{c_iri}> .\n")
        cmd = [self.binary, str(self._data), q.name, "--cert", str(cert)]
        if self.profile == "owl":
            cmd += ["--profile", "owl"]
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=self.timeout)
        except (subprocess.TimeoutExpired, OSError) as e:
            return Evidence(iri, cls, UNKNOWN, f"{type(e).__name__}: {e}")
        finally:
            os.unlink(q.name)
        out = p.stdout + "\n" + p.stderr  # the verdict line is printed on stderr
        verdict = next((l for l in reversed(out.splitlines()) if l.startswith("Verdict:")), "")
        if p.returncode == 0 and verdict.startswith("Verdict: ENTAILED"):
            sha = hashlib.sha256(cert.read_bytes()).hexdigest() if cert.exists() else None
            return Evidence(iri, cls, ENTAILED, verdict, cert.name if sha else None, sha)  # relative to cert_dir
        if p.returncode == 5 and verdict.startswith("Verdict: REFUTED"):
            if self.o.uses_owl_class_axioms():
                # The countermodel is checked for RDFS only. With OWL class axioms in the ontology it does not
                # show that the entity is outside the class under OWL semantics, so it is not a proof of absence.
                return Evidence(iri, cls, NOT_DERIVED, verdict + " [RDFS countermodel only; ontology has OWL axioms]")
            return Evidence(iri, cls, REFUTED, verdict)
        if p.returncode == 1 and verdict.startswith("Verdict: NOT DERIVED"):
            return Evidence(iri, cls, NOT_DERIVED, verdict)
        return Evidence(iri, cls, UNKNOWN, verdict or out.strip()[-300:] or f"exit {p.returncode}")

    # ------------------------------------------------------------------ per entity
    def facts(self, ref: str, workers: int = 4) -> Facts:
        iri = self.o.resolve(ref)
        names = list(self.o.classes)
        if self.available():
            with ThreadPoolExecutor(workers) as ex:
                evs = list(ex.map(lambda c: self.entails_type(iri, c), names))
        else:
            evs = [Evidence(iri, c, UNKNOWN, "LeanRDF binary not found; run `agentguard setup leanrdf`") for c in names]
        by = {e.cls: e for e in evs}
        values, multi = self.o.data_values(iri)
        rel, rel_multi = self.o.object_values(iri)
        self.save()
        return Facts(entity=self.o.entity_id(iri), iri=iri,
                     entailed=[c for c in names if by[c].status == ENTAILED],
                     refuted=[c for c in names if by[c].status == REFUTED],
                     not_derived=[c for c in names if by[c].status == NOT_DERIVED],
                     unknown=[c for c in names if by[c].status == UNKNOWN],
                     evidence=by, values=values, relations=rel, multi_valued={**multi, **rel_multi},
                     closed_world=self.closed_world, sensitive=self.sensitive)

    def entails(self, ref: str, cls: str) -> dict:
        if cls not in self.o.classes:
            from ...core.errors import GuardError
            raise GuardError(f"unknown class {cls!r}")
        ev = self.entails_type(self.o.resolve(ref), cls)
        self.save()
        return {**asdict(ev), "entity": self.o.entity_id(ev.entity), "profile": self.profile}

    def warm(self) -> dict[str, list[str]]:
        return {e: self.facts(e).entailed for e in self.o.entity_names()}

    # ------------------------------------------------------------------ build-time report
    def report(self) -> dict:
        u = self.o.unsupported_constructs()
        return {"profile": self.profile, "closed_world": self.closed_world, "sensitive_classes": self.sensitive,
                "binary_available": self.available(), "binary": self.binary or None, "binary_source": self.binary_source,
                **({} if self.available() else {"fix": "run `agentguard setup leanrdf`"}),
                "unsupported_constructs": u, "classes_exposed": len(self.o.classes),
                "queries_per_entity": len(self.o.classes)}
