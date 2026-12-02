"""Higgsfield MCP OAuth (PKCE) — Plan-Credits wallet, not Open API USD.

Auth server metadata:
  https://mcp.higgsfield.ai/.well-known/oauth-authorization-server

Dynamic client registration + authorization_code + refresh_token.
Tokens live under cache/higgsfield_mcp_oauth/ (gitignored).
Access token is mirrored into os.environ['HIGGSFIELD_MCP_BEARER'] (+ optional .env line).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from .access import load_project_env, project_root

MCP_RESOURCE = "https://mcp.higgsfield.ai/mcp"
AUTH_SERVER_META = (
    "https://mcp.higgsfield.ai/.well-known/oauth-authorization-server"
)
# Fallbacks if metadata fetch fails
AUTH_URI = "https://mcp.higgsfield.ai/oauth2/authorize"
TOKEN_URI = "https://mcp.higgsfield.ai/oauth2/token"
REGISTER_URI = "https://mcp.higgsfield.ai/oauth2/register"
DEFAULT_SCOPES = "openid email offline_access"
DEFAULT_REDIRECT = "http://127.0.0.1:8787/api/higgsfield/oauth/callback"

SETUP_HELP = (
    "Higgsfield-MCP-OAuth (Plan-Credits):\n"
    "1. API starten (Port 8787).\n"
    "2. POST /api/higgsfield/oauth/start → auth_url im Browser öffnen.\n"
    "3. Bei Higgsfield anmelden und freigeben.\n"
    "4. Callback speichert Access-Token als HIGGSFIELD_MCP_BEARER.\n"
    "Kein Open-API-Key nötig — getrennt von HIGGSFIELD_ALLOW_HTTP / HIGGSFIELD_API_KEY."
)

# state → {verifier, created_at}
_OAUTH_PENDING: dict[str, dict[str, Any]] = {}


def _cache_dir() -> Path:
    path = project_root() / "cache" / "higgsfield_mcp_oauth"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _client_path() -> Path:
    return _cache_dir() / "client.json"


def _token_path() -> Path:
    return _cache_dir() / "tokens.json"


def oauth_redirect_uri() -> str:
    load_project_env()
    return (
        os.environ.get("HIGGSFIELD_MCP_OAUTH_REDIRECT_URI") or ""
    ).strip() or DEFAULT_REDIRECT


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def load_client() -> dict[str, Any]:
    return _load_json(_client_path())


def save_client(data: dict[str, Any]) -> None:
    _save_json(
        _client_path(),
        {**data, "updated_at": datetime.now(timezone.utc).isoformat()},
    )


def load_tokens() -> dict[str, Any]:
    return _load_json(_token_path())


def save_tokens(data: dict[str, Any]) -> None:
    _save_json(
        _token_path(),
        {**data, "updated_at": datetime.now(timezone.utc).isoformat()},
    )


def clear_tokens() -> None:
    path = _token_path()
    if path.is_file():
        path.unlink()
    # Keep registered client_id — re-register only if needed
    if "HIGGSFIELD_MCP_BEARER" in os.environ:
        os.environ.pop("HIGGSFIELD_MCP_BEARER", None)
    _strip_bearer_from_dotenv()


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def fetch_auth_server_meta() -> dict[str, Any]:
    try:
        with httpx.Client(timeout=20.0) as client:
            r = client.get(AUTH_SERVER_META)
        if r.status_code >= 400:
            return {}
        data = r.json()
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _endpoints() -> dict[str, str]:
    meta = fetch_auth_server_meta()
    return {
        "authorization_endpoint": str(
            meta.get("authorization_endpoint") or AUTH_URI
        ),
        "token_endpoint": str(meta.get("token_endpoint") or TOKEN_URI),
        "registration_endpoint": str(
            meta.get("registration_endpoint") or REGISTER_URI
        ),
    }


def ensure_client() -> dict[str, Any]:
    """Dynamic client registration (public client, PKCE, auth_method=none)."""
    existing = load_client()
    redirect = oauth_redirect_uri()
    if (
        existing.get("client_id")
        and redirect in (existing.get("redirect_uris") or [redirect])
    ):
        return existing

    endpoints = _endpoints()
    payload = {
        "client_name": "Loop Pipeline Higgsfield MCP",
        "redirect_uris": [redirect],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
        "scope": DEFAULT_SCOPES,
        "application_type": "web",
    }
    with httpx.Client(timeout=30.0) as client:
        r = client.post(endpoints["registration_endpoint"], json=payload)
    if r.status_code >= 400:
        raise RuntimeError(
            f"MCP OAuth client registration failed: {r.status_code} {r.text[:400]}"
        )
    data = r.json()
    if not isinstance(data, dict) or not data.get("client_id"):
        raise RuntimeError(f"MCP OAuth registration: no client_id in {data}")
    save_client(
        {
            "client_id": data["client_id"],
            "client_secret": data.get("client_secret"),
            "redirect_uris": data.get("redirect_uris") or [redirect],
            "token_endpoint_auth_method": data.get(
                "token_endpoint_auth_method", "none"
            ),
            "registration_response": {
                k: data.get(k)
                for k in (
                    "client_id_issued_at",
                    "client_secret_expires_at",
                    "scope",
                )
            },
        }
    )
    return load_client()


def build_auth_url() -> dict[str, Any]:
    """Start OAuth: register client if needed, return browser auth_url."""
    try:
        client = ensure_client()
    except Exception as exc:  # noqa: BLE001
        return {
            "ok": False,
            "auth_url": None,
            "error": str(exc),
            "setup_help": SETUP_HELP,
        }

    endpoints = _endpoints()
    verifier, challenge = _pkce_pair()
    state = secrets.token_urlsafe(24)
    _OAUTH_PENDING[state] = {
        "verifier": verifier,
        "created_at": time.time(),
        "client_id": client["client_id"],
        "redirect_uri": oauth_redirect_uri(),
    }
    # Drop stale pending states (>30 min)
    cutoff = time.time() - 1800
    for key, meta in list(_OAUTH_PENDING.items()):
        if float(meta.get("created_at") or 0) < cutoff:
            _OAUTH_PENDING.pop(key, None)

    params = {
        "response_type": "code",
        "client_id": client["client_id"],
        "redirect_uri": oauth_redirect_uri(),
        "scope": DEFAULT_SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": MCP_RESOURCE,
    }
    return {
        "ok": True,
        "auth_url": f"{endpoints['authorization_endpoint']}?{urlencode(params)}",
        "state": state,
        "redirect_uri": oauth_redirect_uri(),
        "client_id": client["client_id"],
        "scopes": DEFAULT_SCOPES,
        "setup_help": None,
    }


def exchange_code(code: str, state: str | None) -> dict[str, Any]:
    if not state or state not in _OAUTH_PENDING:
        return {"ok": False, "error": "Ungültiger oder abgelaufener OAuth-State"}
    pending = _OAUTH_PENDING.pop(state)
    client = load_client()
    client_id = pending.get("client_id") or client.get("client_id")
    if not client_id:
        return {"ok": False, "error": "Kein client_id — erneut /oauth/start"}

    endpoints = _endpoints()
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": pending.get("redirect_uri") or oauth_redirect_uri(),
        "client_id": client_id,
        "code_verifier": pending["verifier"],
        "resource": MCP_RESOURCE,
    }
    with httpx.Client(timeout=45.0) as http:
        r = http.post(
            endpoints["token_endpoint"],
            data=data,
            headers={"Accept": "application/json"},
        )
    if r.status_code >= 400:
        return {
            "ok": False,
            "error": f"Token-Austausch fehlgeschlagen: {r.status_code} {r.text[:400]}",
        }
    body = r.json()
    if not isinstance(body, dict) or not body.get("access_token"):
        return {"ok": False, "error": f"Kein access_token in Antwort: {body}"}

    stored = _persist_token_response(body, client_id=str(client_id))
    sync_bearer_to_env(stored.get("access_token") or "")
    return {
        "ok": True,
        "expires_at": stored.get("expires_at"),
        "has_refresh_token": bool(stored.get("refresh_token")),
        "token_type": stored.get("token_type") or "Bearer",
        "scope": stored.get("scope"),
    }


def _persist_token_response(
    body: dict[str, Any], *, client_id: str | None = None
) -> dict[str, Any]:
    now = time.time()
    expires_in = body.get("expires_in")
    try:
        expires_at = now + float(expires_in) if expires_in is not None else None
    except (TypeError, ValueError):
        expires_at = None
    prev = load_tokens()
    stored = {
        "access_token": body.get("access_token"),
        "refresh_token": body.get("refresh_token") or prev.get("refresh_token"),
        "token_type": body.get("token_type") or "Bearer",
        "scope": body.get("scope") or DEFAULT_SCOPES,
        "expires_in": expires_in,
        "expires_at": expires_at,
        "client_id": client_id or prev.get("client_id") or load_client().get("client_id"),
        "raw_keys": sorted(body.keys()),
    }
    save_tokens(stored)
    return stored


def refresh_access_token() -> dict[str, Any]:
    tokens = load_tokens()
    refresh = (tokens.get("refresh_token") or "").strip()
    if not refresh:
        return {"ok": False, "error": "Kein refresh_token gespeichert"}
    client = load_client()
    client_id = tokens.get("client_id") or client.get("client_id")
    if not client_id:
        return {"ok": False, "error": "Kein client_id"}

    endpoints = _endpoints()
    data = {
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": client_id,
        "resource": MCP_RESOURCE,
    }
    with httpx.Client(timeout=45.0) as http:
        r = http.post(
            endpoints["token_endpoint"],
            data=data,
            headers={"Accept": "application/json"},
        )
    if r.status_code >= 400:
        return {
            "ok": False,
            "error": f"Refresh fehlgeschlagen: {r.status_code} {r.text[:400]}",
        }
    body = r.json()
    if not isinstance(body, dict) or not body.get("access_token"):
        return {"ok": False, "error": f"Kein access_token nach Refresh: {body}"}
    stored = _persist_token_response(body, client_id=str(client_id))
    sync_bearer_to_env(stored.get("access_token") or "")
    return {
        "ok": True,
        "expires_at": stored.get("expires_at"),
        "has_refresh_token": bool(stored.get("refresh_token")),
    }


def access_token_valid(*, skew_seconds: float = 60.0) -> bool:
    tokens = load_tokens()
    token = (tokens.get("access_token") or "").strip()
    if not token:
        return False
    expires_at = tokens.get("expires_at")
    if expires_at is None:
        return True
    try:
        return float(expires_at) > time.time() + skew_seconds
    except (TypeError, ValueError):
        return True


def get_access_token(*, refresh_if_needed: bool = True) -> str | None:
    """Return a usable access token, refreshing when near expiry."""
    if access_token_valid():
        token = (load_tokens().get("access_token") or "").strip()
        if token:
            os.environ["HIGGSFIELD_MCP_BEARER"] = token
            return token
    if refresh_if_needed and (load_tokens().get("refresh_token") or "").strip():
        result = refresh_access_token()
        if result.get("ok"):
            token = (load_tokens().get("access_token") or "").strip()
            return token or None
    return None


def sync_bearer_to_env(access_token: str, *, write_dotenv: bool = True) -> None:
    """Put bearer into process env and optionally upsert .env line."""
    token = (access_token or "").strip()
    if not token:
        return
    os.environ["HIGGSFIELD_MCP_BEARER"] = token
    if write_dotenv:
        _upsert_bearer_dotenv(token)


def _upsert_bearer_dotenv(token: str) -> None:
    env_path = project_root() / ".env"
    line = f"HIGGSFIELD_MCP_BEARER={token}\n"
    if not env_path.is_file():
        env_path.write_text(
            "# Local secrets — never commit\n" + line, encoding="utf-8"
        )
        return
    text = env_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(?m)^[ \t]*#?[ \t]*HIGGSFIELD_MCP_BEARER[ \t]*=.*$"
    )
    if pattern.search(text):
        text = pattern.sub(f"HIGGSFIELD_MCP_BEARER={token}", text, count=1)
        if not text.endswith("\n"):
            text += "\n"
        env_path.write_text(text, encoding="utf-8")
        return
    if not text.endswith("\n"):
        text += "\n"
    env_path.write_text(text + line, encoding="utf-8")


def _strip_bearer_from_dotenv() -> None:
    env_path = project_root() / ".env"
    if not env_path.is_file():
        return
    text = env_path.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(?m)^[ \t]*HIGGSFIELD_MCP_BEARER[ \t]*=.*\n?"
    )
    new = pattern.sub("", text)
    if new != text:
        env_path.write_text(new, encoding="utf-8")


def oauth_status() -> dict[str, Any]:
    client = load_client()
    tokens = load_tokens()
    has_access = bool((tokens.get("access_token") or "").strip())
    has_refresh = bool((tokens.get("refresh_token") or "").strip())
    return {
        "configured": True,  # dynamic registration — no static client secret required
        "authorized": has_access or has_refresh,
        "access_token_valid": access_token_valid(),
        "has_refresh_token": has_refresh,
        "redirect_uri": oauth_redirect_uri(),
        "scopes": DEFAULT_SCOPES,
        "resource": MCP_RESOURCE,
        "authorization_endpoint": AUTH_URI,
        "token_endpoint": TOKEN_URI,
        "client_id_set": bool(client.get("client_id")),
        "client_id": client.get("client_id"),
        "expires_at": tokens.get("expires_at"),
        "env_bearer_set": bool(
            (os.environ.get("HIGGSFIELD_MCP_BEARER") or "").strip()
        ),
        "setup_help": SETUP_HELP,
    }
