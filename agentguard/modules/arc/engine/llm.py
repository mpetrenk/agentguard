"""Thin JSON-mode chat client for any OpenAI-compatible endpoint.

OpenAI:  set OPENAI_API_KEY.
Ollama:  ARC_BASE_URL=http://localhost:11434/v1 OPENAI_API_KEY=ollama
"""
from __future__ import annotations

import json
import os

from openai import OpenAI


class LLM:
    def __init__(self) -> None:
        self.client = OpenAI(base_url=os.environ.get("ARC_BASE_URL") or None)

    def json(self, model: str, messages: list[dict], temperature: float = 0.0) -> dict:
        resp = self.client.chat.completions.create(
            model=model,
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"},
        )
        return json.loads(resp.choices[0].message.content)
