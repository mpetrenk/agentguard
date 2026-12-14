"""A project is a directory (or one JSON file) that holds everything domain-specific.

The code never contains domain content. Everything about a domain lives here:

  agentguard.json   settings (this file)
  ontology.ttl      any RDF ontology/graph rdflib can read (Turtle, RDF/XML, N-Triples, JSON-LD, ...)
  policies/         any policy documents as .txt or .md
  tools.json        the agent's tools and how they map to authorization requests
  build/            generated artifacts

Every setting has a default, so a minimal agentguard.json can be `{}`.
"""
from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError

DEFAULTS: dict = {
    "name": None,
    "ontology": "ontology.ttl",          # path or list of paths, relative to the project
    "policies": "policies",              # directory of .txt / .md documents
    "tools": "tools.json",
    "build": "build",
    "modules": {"facts": True, "reasoning": True, "actions": True},
    "facts": {                           # module 1: LeanRDF
        "profile": "owl",                # rdfs | owl: which entailment rules the verified checker applies
        "closed_world": True,            # treat "not derived" as "not a member", except for sensitive classes
        "sensitive_classes": [],         # classes where only a proof of absence counts (e.g. restricted data)
        "binary": None,                  # path to leanrdf-demo; else $LEANRDF_BIN or the sibling build
        "strict_ontology": False,        # fail the build if the ontology uses constructs the checker may not cover
        "classes": None,                 # optional allowlist of class names exposed to the other modules
        "properties": None,              # optional allowlist of property names exposed to the other modules
    },
    "reasoning": {                       # module 2: ARc or its simulator
        "backend": "simulator",
        "outputs": [],                   # [{"name","type","description"}] quantities the policy model must define
        "compile_runs": 2,               # compile N times; Z3 checks the results are equivalent (drift detection)
        "check_entities": True,          # test the compiled rules against every entity's own facts at build time
        "check_entities_limit": 500,
        "domain_context": "",            # free text passed to the LLM prompts, optional
    },
    "actions": {                         # module 3: Cedar
        "domain_context": "",
    },
    "llm": {"compile_model": "gpt-4.1", "answer_models": ["gpt-4.1", "gpt-4.1-mini"]},
}


def _merge(base: dict, over: dict, path: str = "") -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if k not in base:
            raise ConfigError(f"unknown setting {path + k!r} (valid: {sorted(base)})")
        if isinstance(base[k], dict) and base[k] and isinstance(v, dict):
            out[k] = _merge(base[k], v, f"{path}{k}.")
        else:
            out[k] = v
    return out


@dataclass
class Project:
    root: Path
    cfg: dict

    @staticmethod
    def load(path: str | Path | None = None) -> "Project":
        path = Path(path or os.environ.get("AGENTGUARD_PROJECT") or ".").resolve()
        cfg_file = path if path.is_file() else path / "agentguard.json"
        user = json.loads(cfg_file.read_text()) if cfg_file.exists() else {}
        root = cfg_file.parent
        cfg = _merge(DEFAULTS, user)
        if os.environ.get("ARC_COMPILE_MODEL"):
            cfg["llm"]["compile_model"] = os.environ["ARC_COMPILE_MODEL"]
        if os.environ.get("ARC_MODELS"):
            cfg["llm"]["answer_models"] = [m.strip() for m in os.environ["ARC_MODELS"].split(",")]
        if cfg["facts"]["profile"] not in ("rdfs", "owl"):
            raise ConfigError("facts.profile must be 'rdfs' or 'owl'")
        if cfg["reasoning"]["backend"] != "simulator":
            raise ConfigError("reasoning.backend: only 'simulator' is implemented (a Bedrock backend is a future seam)")
        return Project(root, cfg)

    # ---- paths ----
    def _p(self, rel: str) -> Path:
        return (self.root / rel).resolve()

    @property
    def name(self) -> str:
        return self.cfg["name"] or self.root.name

    @property
    def ontology_paths(self) -> list[Path]:
        v = self.cfg["ontology"]
        return [self._p(x) for x in ([v] if isinstance(v, str) else v)]

    @property
    def policy_files(self) -> list[Path]:
        d = self._p(self.cfg["policies"])
        if d.is_file():
            return [d]
        return sorted([*d.glob("*.txt"), *d.glob("*.md")]) if d.exists() else []

    @property
    def tools_path(self) -> Path:
        return self._p(self.cfg["tools"])

    @property
    def build_dir(self) -> Path:
        return self._p(self.cfg["build"])

    def enabled(self, module: str) -> bool:
        return bool(self.cfg["modules"][module])
