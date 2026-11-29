"""Reviewer session cookies keyed by reviewer display name + shared password."""
from __future__ import annotations

import hmac
import os
import secrets

COOKIE = "passport_session"
# token -> reviewer display name
_sessions: dict[str, str] = {}


def check_password(password: str) -> bool:
    expected = os.environ.get("PASSPORT_REVIEWER_PASSWORD", "demo")
    return hmac.compare_digest(password.encode(), expected.encode())


def password_is_default() -> bool:
    return "PASSPORT_REVIEWER_PASSWORD" not in os.environ


def login(name: str) -> str:
    token = secrets.token_urlsafe(32)
    _sessions[token] = name or "reviewer"
    return token


def is_valid(token: str | None) -> bool:
    return bool(token) and token in _sessions


def session_name(token: str | None) -> str:
    return _sessions.get(token or "", "")


def rename(token: str | None, name: str) -> None:
    if token in _sessions:
        _sessions[token] = name or "reviewer"


def logout(token: str | None) -> None:
    _sessions.pop(token or "", None)
