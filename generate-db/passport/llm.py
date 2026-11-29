"""Minimal client for an OpenAI-compatible /chat/completions endpoint (JSON mode).

Env: OPENAI_API_KEY (required), OPENAI_BASE_URL (default https://api.openai.com/v1),
     OPENAI_MODEL (default gpt-4o-mini), OPENAI_TIMEOUT seconds (default 60).

Demo replay: PASSPORT_LLM_REPLAY_DIR pointing at capture_llm.py output makes chat_json
return the captured provider responses for the two staged documents instantly, with no
live request. Replay is keyed by the exact prompt hash, so a mismatched prompt never
serves a cached answer; when a key is also configured, a miss falls through to the live
call, and without a key the import's auto mode falls back to the offline rules path.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


def configured() -> bool:
    return bool(os.environ.get("OPENAI_API_KEY"))


def model_name() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-4o-mini")


# --- replay / capture ----------------------------------------------------------------------

_replay: dict[str, dict] = {}
_probe: bool = False
_probe_hit: bool = False


class _ProbeMiss(Exception):
    """Raised by chat_json in probe mode to signal a replay miss."""


def prompt_key(system: str, user: str) -> str:
    return hashlib.sha256(f"{system}\x00{user}".encode()).hexdigest()[:16]


def load_replay(directory: str | os.PathLike) -> int:
    """Load captured provider responses (prompt-hash keyed files); clears anything loaded."""
    _replay.clear()
    d = Path(directory)
    if not d.is_dir():
        return 0
    for f in sorted(d.glob("*.json")):
        obj = json.loads(f.read_text(encoding="utf-8"))
        k = obj.get("key") if isinstance(obj, dict) and obj.get("key") else f.stem
        _replay[k] = obj["payload"] if isinstance(obj, dict) and "payload" in obj else obj
    return len(_replay)


def replay_active() -> bool:
    return bool(_replay)


def peek_replayed_data(llm_fn) -> bool:
    """Whether the next llm-path call would be served from replay.

    Probes by running llm_fn with chat_json in probe mode: a replay hit returns
    immediately without any live call; a miss raises _ProbeMiss (caught here). Any
    downstream extraction error is surfaced through _probe_hit, which is why the stamp is
    decided before the real run, not from whichever run happens to succeed.
    """
    global _probe, _probe_hit
    _probe, start_hit = True, _probe_hit
    try:
        llm_fn()
        return _probe_hit
    except Exception:
        return _probe_hit
    finally:
        _probe, _probe_hit = False, start_hit


def capture_dir() -> Path | None:
    raw = os.environ.get("PASSPORT_CAPTURE_LLM_DIR", "")
    return Path(raw) if raw and Path(raw).is_dir() else None


def _save_capture(d: Path, k: str, payload: dict) -> None:
    safe_model = model_name().replace(":", "-").replace("/", "-")
    path = d / f"{safe_model}-{k}.json"
    if path.exists():
        return
    path.write_text(json.dumps(dict(model=model_name(), key=k,
                                    saved_at=time.strftime("%Y-%m-%dT%H:%M:%S"), payload=payload),
                               ensure_ascii=False, indent=1), encoding="utf-8")
    log.info("captured llm response %s -> %s", k, path.name)


def chat_json(system: str, user: str) -> dict:
    global _probe_hit
    k = prompt_key(system, user)
    if _probe:
        hit = _replay.get(k)
        _probe_hit = hit is not None
        if hit is None:
            raise _ProbeMiss
        return hit
    if _replay and (hit := _replay.get(k)) is not None:
        log.info("llm replay hit %s: served from cached capture, no live call", k)
        raw = json.dumps(hit)  # run through the same fence/parse path as a live answer
    else:
        raw = _chat_live(system, user)
    m = re.search(r"\{.*\}", raw, re.S)  # tolerate ```json fences
    result = json.loads(m.group(0) if m else raw)
    if d := capture_dir():
        _save_capture(d, k, result)
    return result


def _chat_live(system: str, user: str) -> str:
    if not configured():
        raise LLMError("OPENAI_API_KEY is not set")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    body = {"model": model_name(),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            # Reasoning models (e.g. GLM on Spur) emit hidden reasoning tokens before the
            # answer and are slow; cap generously rather than budget-tight (caps only guard
            # against runaway generation, they don't steer the model).
            "max_tokens": int(os.environ.get("OPENAI_MAX_TOKENS", "50000"))}
    req = urllib.request.Request(
        f"{base}/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"})
    # Spur's gateway occasionally answers 502 mid-generation; retry transient
    # failures once (auth/bad-request errors are not retried). Each attempt re-sends
    # the current req, which is identical here because the request body never changes.
    for attempt in (1, 2):
        try:
            t0 = time.monotonic()
            with urllib.request.urlopen(req, timeout=float(os.environ.get("OPENAI_TIMEOUT", "600"))) as r:
                payload = json.load(r)
            usage = payload.get("usage") or {}
            log.info("llm call ok: %.1fs, prompt=%s, completion=%s (reasoning=%s)",
                     time.monotonic() - t0, usage.get("prompt_tokens"), usage.get("completion_tokens"),
                     (usage.get("completion_tokens_details") or {}).get("reasoning_tokens"))
            return payload["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            if e.code in (502, 503) and attempt == 1:
                log.warning("Spur gateway %d on attempt 1; retrying", e.code)
                import time as _t
                _t.sleep(3)
                continue
            raise LLMError(f"HTTP {e.code}: {e.read()[:300]!r}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 1:
                log.warning("upstream read failed (%s); retrying once", e)
                continue
            raise LLMError(str(e)) from e
    raise LLMError("unreachable")
