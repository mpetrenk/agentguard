"""Append-only JSONL audit log of every decision."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path


class Audit:
    def __init__(self, path: Path):
        self.path, self._lock = path, threading.Lock()

    def log(self, out: dict) -> dict:
        line = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **{k: v for k, v in out.items() if k != "translations"}}
        with self._lock, self.path.open("a") as fh:
            fh.write(json.dumps(line, default=str) + "\n")
        return out
