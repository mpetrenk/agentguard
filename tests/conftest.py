import shutil
from pathlib import Path

import pytest

from agentguard.app import App

FIX = Path(__file__).parent / "fixtures"
CODE = Path(__file__).resolve().parents[1] / "agentguard"
EMULATOR = CODE / "modules" / "arc" / "engine"


class FakeLLM:
    """Returns one canned JSON reply, so translation-dependent paths run offline."""
    def __init__(self, reply: dict):
        self.reply = reply

    def json(self, model, messages, temperature=0.0):
        return self.reply


def copy_project(tmp_path: Path, name: str) -> Path:
    dst = tmp_path / name
    shutil.copytree(FIX / name, dst)
    return dst


@pytest.fixture
def project(tmp_path):
    return lambda name: copy_project(tmp_path, name)


@pytest.fixture
def app(project):
    def make(name, llm=None):
        a = App(project(name), llm=llm)
        if not a.facts.available():
            pytest.skip("LeanRDF binary not built (see 3-leanrdf/README.md)")
        return a
    return make
