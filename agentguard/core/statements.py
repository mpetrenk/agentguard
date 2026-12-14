"""Policy documents -> numbered statements. Domain-neutral text handling only."""
from __future__ import annotations

import re
from pathlib import Path

BULLET = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s*")
HEADING = re.compile(r"^\s*#+\s*")


def _looks_like_title(line: str, is_first: bool) -> bool:
    words = line.split()
    ends = line.rstrip()[-1:] in ".!?:;"
    return not ends and len(words) <= 8 and (is_first or HEADING.match(line) is not None)


def load_statements(files: list[Path]) -> list[str]:
    out: list[str] = []
    for f in files:
        first = True
        for raw in f.read_text().splitlines():
            if not raw.strip():
                continue
            if HEADING.match(raw) or _looks_like_title(raw, first and not BULLET.match(raw)):
                first = False
                continue
            first = False
            line = BULLET.sub("", raw).strip()
            for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", line):
                if len(s.split()) >= 2:  # keep short rules like "No refunds."
                    out.append(s.strip())
    return out
