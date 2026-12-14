"""HTTP entry points for one project ($AGENTGUARD_PROJECT).

  POST /v1/check/action   {tool, args, principal}         action guardrail (Cedar + entitlements)
  POST /v1/check/answer   {question, answer, subject?}    reasoning guardrail (SMT over certified facts)
  POST /v1/facts          {entity}                        certified facts
  POST /v1/entails        {entity, cls}                   one certified class query
  GET  /v1/policy         build report
  GET  /v1/info, /healthz
"""
from __future__ import annotations

import json

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .core.errors import ConfigError, GuardError

app = FastAPI(title="agentguard", version="0.2")
_app = None


def get():
    global _app
    if _app is None:
        from .app import App
        try:
            _app = App()
        except ConfigError as e:
            raise HTTPException(503, str(e))
    return _app


class ActionReq(BaseModel):
    tool: str
    args: dict = Field(default_factory=dict)
    principal: dict


class AnswerReq(BaseModel):
    question: str
    answer: str
    subject: str | None = None
    models: list[str] | None = None


class FactsReq(BaseModel):
    entity: str


class EntailsReq(BaseModel):
    entity: str
    cls: str


def _run(fn, *a):
    try:
        return fn(*a)
    except GuardError as e:
        raise HTTPException(400, str(e))
    except ConfigError as e:
        raise HTTPException(409, str(e))


@app.post("/v1/check/action")
def check_action(r: ActionReq):
    return _run(get().check_action, r.tool, r.args, r.principal)


@app.post("/v1/check/answer")
def check_answer(r: AnswerReq):
    return _run(get().check_answer, r.question, r.answer, r.subject, r.models)


@app.post("/v1/facts")
def facts(r: FactsReq):
    return _run(lambda e: get().get_facts(e).view(), r.entity)


@app.post("/v1/entails")
def entails(r: EntailsReq):
    return _run(get().entails, r.entity, r.cls)


@app.get("/v1/policy")
def policy():
    p = get().p.build_dir / "report.json"
    if not p.exists():
        raise HTTPException(503, "not built")
    return json.loads(p.read_text())


@app.get("/v1/info")
def info():
    return get().info()


@app.get("/")
def root():
    return {"service": "agentguard", "project": get().p.name, "interactive_docs": "/docs",
            "endpoints": {"POST /v1/check/action": "gate a tool call", "POST /v1/check/answer": "check an answer",
                          "POST /v1/facts": "certified facts", "POST /v1/entails": "one class query",
                          "GET /v1/policy": "build report", "GET /v1/info": "project info", "GET /healthz": "health"}}


@app.get("/healthz")
def healthz():
    a = get()
    out = {"ok": True, "lean_available": a.facts.available(), "stale_build": a.stale, "modules": a.p.cfg["modules"]}
    if not a.facts.available():
        out["fix"] = "run `agentguard setup leanrdf`"
    return out
