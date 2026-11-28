"""Minimal client for an OpenAI-compatible /chat/completions endpoint (JSON mode).

Env: OPENAI_API_KEY (required), OPENAI_BASE_URL (default https://api.openai.com/v1),
     OPENAI_MODEL (default gpt-4o-mini), OPENAI_TIMEOUT seconds (default 60).
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request


class LLMError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def model_name() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


def chat_json(system: str, user: str) -> dict:
    if not configured():
        raise LLMError("OPENAI_API_KEY is not set")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    body = {"model": model_name(),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"}}
    req = urllib.request.Request(
        f"{base}/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=float(os.environ.get("OPENAI_TIMEOUT", 60))) as r:
            content = json.load(r)["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)  # tolerate ```json fences
        return json.loads(m.group(0) if m else content)
    except urllib.error.HTTPError as e:
        raise LLMError(f"HTTP {e.code}: {e.read()[:300]!r}") from e
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, json.JSONDecodeError) as e:
        raise LLMError(str(e)) from e
