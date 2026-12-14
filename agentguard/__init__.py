"""agentguard: guardrails for AI agents, built from any ontology and policy documents.

    from agentguard import Guard
    g = Guard("path/to/project")   # a directory with agentguard.json, ontology, policies/, tools.json
    g.build()                       # compile policies (uses an LLM); then review build/report.json
    g.check_action("tool", {...}, {"id": "agent-1", ...})
    g.check_answer("question", "answer", subject="entity")
"""
from .app import App
from .core.errors import ConfigError, GuardError
from .core.project import Project

Guard = App

__version__ = "0.1.0"
__all__ = ["Guard", "App", "Project", "GuardError", "ConfigError", "__version__"]
