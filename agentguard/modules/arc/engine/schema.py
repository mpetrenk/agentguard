"""Policy model: typed variables plus SMT-LIB rules, each tied to source statements."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from z3 import Bool, BoolRef, Int, Real, Z3Exception, parse_smt2_string

NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
CTORS = {"bool": Bool, "int": Int, "real": Real}


@dataclass
class Variable:
    name: str
    type: str  # bool | int | real
    description: str = ""


@dataclass
class Rule:
    id: str            # R1, R2, ...
    smt: str           # an SMT-LIB boolean term, no declarations
    sources: list[str]  # source statements copied verbatim by code, never by the LLM


@dataclass
class PolicyModel:
    variables: list[Variable]
    rules: list[Rule]
    statements: list[str] = field(default_factory=list)  # all segmented source statements

    def z3_vars(self) -> dict:
        return {v.name: CTORS[v.type](v.name) for v in self.variables}

    def parse(self, smt: str) -> BoolRef:
        """Parse one SMT-LIB boolean term over the declared variables."""
        try:
            asserts = parse_smt2_string(f"(assert {smt})", decls=self.z3_vars())
        except Z3Exception as e:
            raise ValueError(f"cannot parse {smt!r}: {e}") from e
        if len(asserts) != 1:
            raise ValueError(f"expected one term, got {len(asserts)}: {smt!r}")
        return asserts[0]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)

    @staticmethod
    def from_json(text: str) -> "PolicyModel":
        d = json.loads(text)
        return PolicyModel(
            [Variable(**v) for v in d["variables"]],
            [Rule(**r) for r in d["rules"]],
            d.get("statements", []),
        )
