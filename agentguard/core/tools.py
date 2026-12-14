"""Tool catalog: what the agent can call, and how a call becomes an authorization request.

tools.json
{
  "principal": {"type": "Agent", "attributes": {"<name>": "String|Long|Boolean"}, "notes": "optional text"},
  "resource_types": {"<Type>": {"attributes": ["<ontology property name>", ...], "notes": "optional"}},
  "tools": {
    "<tool>": {
      "description": "...",
      "resource_type": "<Type>",
      "resource_arg": "<arg name>" | null,          # null: the tool acts on no particular entity
      "args": {"<arg>": "entity" | "entity_list" | "int" | "string" | "bool"},
      "entitlements": [                              # optional numeric/logic checks by the reasoning module
        {"claim": "(= someVariable {intArg})", "subject_arg": "<entity arg>", "require": "VALID"}
      ]
    }
  }
}
Arguments of kind int/string/bool become the Cedar request context. Claim templates may only interpolate
int and bool arguments, so an agent cannot inject logic through a string.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigError, GuardError
from .ontology import Ontology

CEDAR_ATTR = {"bool": "Boolean", "int": "Long", "string": "String", "entity": "String"}
CEDAR_CTX = {"int": "Long", "string": "String", "bool": "Boolean"}
ARG_KINDS = {"entity", "entity_list", "int", "string", "bool"}
ID_RE = re.compile(r"^[A-Za-z0-9_.:@/#%~+,;=&?!$()*\-]{1,300}$")  # IRI-safe; no quotes, backslashes, spaces
VALID_REQUIRE = {"VALID", "SATISFIABLE"}


def cedar_quote(s: str) -> str:
    if not ID_RE.match(s):
        raise GuardError(f"identifier {s!r} has characters that are not allowed in a request")
    return '"' + s + '"'


@dataclass
class Tools:
    principal_type: str
    principal_attrs: dict[str, str]
    principal_notes: str
    resource_types: dict[str, dict]
    tools: dict[str, dict]

    @staticmethod
    def load(path: Path, onto: Ontology | None = None) -> "Tools":
        if not Path(path).exists():
            raise ConfigError(f"tool catalog not found: {path}")
        d = json.loads(Path(path).read_text())
        p = d.get("principal", {})
        t = Tools(p.get("type", "Agent"), p.get("attributes", {}), p.get("notes", ""),
                  d.get("resource_types", {}), d.get("tools", {}))
        t.validate(onto)
        return t

    # ------------------------------------------------------------------ validation
    def validate(self, onto: Ontology | None) -> None:
        for k, ty in self.principal_attrs.items():
            if ty not in ("String", "Long", "Boolean"):
                raise ConfigError(f"principal attribute {k}: type must be String, Long or Boolean")
        for rt, spec in self.resource_types.items():
            if onto is not None:
                self.resource_attr_types(onto, rt)
        for name, tool in self.tools.items():
            rt = tool.get("resource_type")
            if rt not in self.resource_types:
                raise ConfigError(f"tool {name}: resource_type {rt!r} is not defined in resource_types")
            args = tool.get("args", {})
            for a, kind in args.items():
                if kind not in ARG_KINDS:
                    raise ConfigError(f"tool {name}: argument {a!r} has unknown kind {kind!r} (valid: {sorted(ARG_KINDS)})")
            ra = tool.get("resource_arg")
            if ra is not None and args.get(ra) not in ("entity", "entity_list"):
                raise ConfigError(f"tool {name}: resource_arg {ra!r} must be an entity or entity_list argument")
            for a, k in args.items():
                if k == "entity_list" and a != ra:
                    raise ConfigError(f"tool {name}: entity_list argument {a!r} must be the resource_arg "
                                      "(a list that is not the resource cannot be passed to Cedar)")
            for ent in tool.get("entitlements", []):
                for ph in re.findall(r"\{(\w+)\}", ent["claim"]):
                    if args.get(ph) not in ("int", "bool"):
                        raise ConfigError(f"tool {name}: claim placeholder {{{ph}}} must name an int or bool argument")
                if args.get(ent["subject_arg"]) not in ("entity", "entity_list"):
                    raise ConfigError(f"tool {name}: entitlement subject_arg {ent['subject_arg']!r} must be an entity argument")
                if ent.get("require", "VALID") not in VALID_REQUIRE:
                    raise ConfigError(f"tool {name}: entitlement require must be one of {sorted(VALID_REQUIRE)}")

    def context_args(self, tool: str) -> dict[str, str]:
        return {a: k for a, k in self.tools[tool].get("args", {}).items() if k in CEDAR_CTX}

    def context_entities(self, tool: str) -> list[str]:
        """Entity arguments other than the resource. Their id and certified classes go into the Cedar context."""
        t = self.tools[tool]
        return [a for a, k in t.get("args", {}).items() if k == "entity" and a != t.get("resource_arg")]

    def context_shape(self, tool: str) -> dict[str, dict]:
        out = {a: {"type": CEDAR_CTX[k], "required": True} for a, k in self.context_args(tool).items()}
        strset = {"type": "Set", "element": {"type": "String"}, "required": True}
        for a in self.context_entities(tool):
            out[a] = {"type": "String", "required": True}
            out[f"{a}Classes"] = dict(strset)
            out[f"{a}AbsentClasses"] = dict(strset)
        return out

    def resource_attr_types(self, o: Ontology, rtype: str) -> dict[str, str]:
        out = {}
        for a in self.resource_types[rtype].get("attributes", []):
            prop = o.data_props.get(a) or o.object_props.get(a)
            if prop is None or prop.kind not in CEDAR_ATTR:
                raise ConfigError(f"resource type {rtype}: attribute {a!r} is not an ontology property of a "
                                  f"Cedar-representable kind (bool, int, string, object); decimals are not supported")
            out[a] = CEDAR_ATTR[prop.kind]
        return out

    # ------------------------------------------------------------------ requests
    def check_call(self, tool: str, args: dict) -> dict:
        spec = self.tools[tool]
        want = spec.get("args", {})
        extra = set(args) - set(want)
        if extra:
            raise GuardError(f"unexpected arguments: {sorted(extra)}")
        out = {}
        for a, kind in want.items():
            v = args.get(a)
            if kind == "entity" and not isinstance(v, str):
                raise GuardError(f"argument {a!r} must be an entity reference (string)")
            elif kind == "entity_list" and not (isinstance(v, list) and v and all(isinstance(x, str) for x in v)):
                raise GuardError(f"argument {a!r} must be a non-empty list of entity references")
            elif kind == "int" and (not isinstance(v, int) or isinstance(v, bool)):
                raise GuardError(f"argument {a!r} must be an integer")
            elif kind == "string" and not isinstance(v, str):
                raise GuardError(f"argument {a!r} must be a string")
            elif kind == "bool" and not isinstance(v, bool):
                raise GuardError(f"argument {a!r} must be a boolean")
            out[a] = v
        return out

    def check_principal(self, principal: dict) -> None:
        if not isinstance(principal.get("id"), str):
            raise GuardError("principal needs a string 'id'")
        cedar_quote(principal["id"])
        py = {"String": str, "Long": int, "Boolean": bool}
        for k, ty in self.principal_attrs.items():
            v = principal.get(k)
            if not isinstance(v, py[ty]) or (ty == "Long" and isinstance(v, bool)):
                raise GuardError(f"principal attribute {k!r} must be of type {ty}")

    # ------------------------------------------------------------------ Cedar schema
    def cedar_schema(self, o: Ontology) -> dict:
        rec = lambda attrs: {"type": "Record", "attributes": {k: {"type": t, "required": True} for k, t in attrs.items()}}
        types = {self.principal_type: {"shape": rec(self.principal_attrs)}, "Class": {}}
        flags = {"provenClasses": {"type": "Set", "element": {"type": "String"}, "required": True},
                 "provenAbsentClasses": {"type": "Set", "element": {"type": "String"}, "required": True}}
        for rt in self.resource_types:
            shape = rec(self.resource_attr_types(o, rt))
            shape["attributes"].update(flags)
            types[rt] = {"memberOfTypes": ["Class"], "shape": shape}
        actions = {n: {"appliesTo": {"principalTypes": [self.principal_type], "resourceTypes": [t["resource_type"]],
                                     "context": {"type": "Record", "attributes": self.context_shape(n)}}}
                   for n, t in self.tools.items()}
        return {"": {"entityTypes": types, "actions": actions}}

    def schema_text_for_llm(self, o: Ontology) -> str:
        lines = ["Entity types:",
                 f"  {self.principal_type} (principal) attributes: "
                 + (", ".join(f"{k}: {v}" for k, v in self.principal_attrs.items()) or "none")
                 + (f"  -- {self.principal_notes}" if self.principal_notes else "")]
        for rt, spec in self.resource_types.items():
            attrs = self.resource_attr_types(o, rt)
            lines.append(f"  {rt} (resource) attributes: " + (", ".join(f"{k}: {v}" for k, v in attrs.items()) or "none")
                         + (f"  -- {spec['notes']}" if spec.get("notes") else "")
                         + '; also has provenClasses: Set<String> and provenAbsentClasses: Set<String>'
                         + ' (see class membership rules below)')
        lines.append("  Class: ontology classes, with ids: " + (", ".join(o.classes) or "none"))
        lines.append("Class membership rules (important):")
        lines.append('  To REQUIRE that the resource is in a class, write:  resource in Class::"<ClassName>"')
        lines.append('  To EXCLUDE a class, write:  resource.provenAbsentClasses.contains("<ClassName>")')
        lines.append('    Never write !(resource in Class::...) : a missing fact is not the same as a proven absence.')
        lines.append("Actions (one per tool; context attributes in parentheses):")
        for name, t in self.tools.items():
            ctx = [f"{k}: {CEDAR_CTX[v]}" for k, v in self.context_args(name).items()]
            for a in self.context_entities(name):
                ctx += [f"{a}: String (entity id)", f"{a}Classes: Set<String> (classes {a} is proven to belong to)",
                        f"{a}AbsentClasses: Set<String> (classes {a} is treated as not belonging to)"]
            lines.append(f'  Action::"{name}" on {t["resource_type"]} (context: {", ".join(ctx) or "none"}) -- {t.get("description", "")}')
        lines.append('  For a context entity, require a class with context.<arg>Classes.contains("<ClassName>") and exclude')
        lines.append('  one with context.<arg>AbsentClasses.contains("<ClassName>").')
        return "\n".join(lines)

    def example_policy(self) -> str:
        """A syntactically valid policy skeleton built from this catalog, not from any domain."""
        name, t = next(iter(self.tools.items()))
        cond = (f'principal.{next(iter(self.principal_attrs))} == "<value>"' if self.principal_attrs
                else 'context.<attribute> == <value>')
        return (f'permit (principal is {self.principal_type}, action == Action::"{name}", '
                f'resource is {t["resource_type"]})\nwhen {{ {cond} && <more conditions> }};\n'
                f'forbid (principal, action == Action::"{name}", resource);')
