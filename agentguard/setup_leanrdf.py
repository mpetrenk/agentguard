"""Locate, install and verify the LeanRDF checker binary (leanrdf-demo).

Lookup order:
  1. facts.binary in the project's agentguard.json
  2. $LEANRDF_BIN
  3. the path recorded by `agentguard setup leanrdf`
  4. `leanrdf-demo` on $PATH
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

REPO = "https://github.com/Volland/rdf-lean"
# The rdf-lean commit agentguard is tested against (Lean toolchain v4.35.0, pinned by the repository).
PINNED_COMMIT = "3ccc0eeaace0e6642fa79fbd5cb9cab929101921"
BIN_REL = Path("elpi/.lake/build/bin/leanrdf-demo")


def data_dir() -> Path:
    if os.environ.get("AGENTGUARD_DATA_DIR"):
        return Path(os.environ["AGENTGUARD_DATA_DIR"])
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "agentguard"


def _record_file() -> Path:
    return data_dir() / "leanrdf.json"


def recorded() -> dict | None:
    f = _record_file()
    try:
        return json.loads(f.read_text()) if f.exists() else None
    except json.JSONDecodeError:
        return None


def find_binary(configured: str | None = None) -> tuple[str | None, str]:
    """(path or None, where it came from)."""
    if configured:
        return configured, "facts.binary"
    if os.environ.get("LEANRDF_BIN"):
        return os.environ["LEANRDF_BIN"], "$LEANRDF_BIN"
    r = recorded()
    if r and Path(r.get("binary", "")).exists():
        return r["binary"], "agentguard setup leanrdf"
    on_path = shutil.which("leanrdf-demo")
    if on_path:
        return on_path, "$PATH"
    return None, "not found: run `agentguard setup leanrdf`"


def _run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def verify(binary: str, src: Path) -> bool:
    ex = src / "elpi" / "examples"
    p = subprocess.run([binary, str(ex / "pets.nt"), str(ex / "query-mammal-owner.nt")],
                       capture_output=True, text=True, timeout=300)
    return p.returncode == 0 and "Verdict: ENTAILED" in (p.stdout + p.stderr)


def setup(prefix: str | None = None, commit: str = PINNED_COMMIT) -> int:
    missing = [t for t in ("git", "lake") if shutil.which(t) is None]
    if missing:
        print(f"missing tools: {missing}.")
        print("Install the Lean toolchain manager first:")
        print("  macOS:  brew install elan-init")
        print("  Linux:  curl https://raw.githubusercontent.com/leanprover/elan/master/elan-init.sh -sSf | sh")
        print("then open a new shell (so `lake` is on PATH) and run this command again.")
        return 1
    src = Path(prefix).expanduser() if prefix else data_dir() / "rdf-lean"
    src.parent.mkdir(parents=True, exist_ok=True)
    if not (src / ".git").exists():
        _run(["git", "init", "-q", str(src)])
        _run(["git", "remote", "add", "origin", REPO], cwd=src)
    _run(["git", "fetch", "-q", "--depth", "1", "origin", commit], cwd=src)
    _run(["git", "checkout", "-q", "--detach", commit], cwd=src)
    print("Building LeanRDF (the first build downloads the Lean toolchain and takes several minutes)...")
    _run(["lake", "build"], cwd=src)
    _run(["lake", "build", "leanrdf-demo"], cwd=src / "elpi")   # the default target does not include the executable
    binary = src / BIN_REL
    if not binary.exists():
        print(f"build finished but {binary} is missing")
        return 1
    if not verify(str(binary), src):
        print("the built binary did not pass the verification query")
        return 1
    _record_file().parent.mkdir(parents=True, exist_ok=True)
    _record_file().write_text(json.dumps({"binary": str(binary), "source": str(src), "commit": commit}, indent=2))
    print(f"LeanRDF ready: {binary}\nverified with the rdf-lean pets example; recorded in {_record_file()}")
    return 0
