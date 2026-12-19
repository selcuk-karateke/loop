"""Higgsfield generation — MCP by default (Plan credits), HTTP only if opted in.

Transports:
  - mcp (default): Cursor MCP / inbox bridge → Plan-Credits (not Open API USD)
  - http (opt-in): Open API Key wallet — only with HIGGSFIELD_ALLOW_HTTP=1

See docs/cost-mcp-vs-api.md — MCP and HTTP are separate wallets.
App must NOT burn the Open API key unless the user explicitly allows it.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .access import load_project_env
from .models import JobRecord, RunManifest, Theme
from .provenance import record_asset, write_provenance_sidecar

logger = logging.getLogger(__name__)

BASE_URL = "https://api.higgsfield.ai"
MCP_URL = "https://mcp.higgsfield.ai/mcp"
# Seedance draft: first call plus retries only when the MCP connection drops.
SEEDANCE_MCP_CONNECTION_ATTEMPTS = 3
# How long to wait for an agent to drop meta/mcp_inbox/<kind>.result.json
_DEFAULT_MCP_WAIT = {
    "scene": 300.0,
    "loop": 900.0,
    "finalize": 900.0,
    "thumbnail": 300.0,
    "audio": 300.0,
}
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_URL_RE = re.compile(r"https://[^\s\"'<>]+")

# MCP image model id (Open API has no Banana slug — scene path is MCP-first).
DEFAULT_IMAGE_MODEL = "nano_banana_2_1"
# Legacy HTTP-only aliases (Soul) — not used for the default scene path.
IMAGE_MODEL_ALIASES = {
    "soul_cinematic": "higgsfield-ai/soul/standard",
    "soul_standard": "higgsfield-ai/soul/standard",
    "soul_v2": "higgsfield-ai/soul/v2/standard",
    "nano_banana_2_1": "nano_banana_2_1",
}

VIDEO_MODEL_ALIASES = {
    "seedance_2_5": "bytedance/seedance-2.5/image-to-video",
}

FINALIZE_MODEL = "bytedance/seedance-2.5/finalize-draft"

TERMINAL = frozenset({"completed", "failed", "nsfw", "canceled", "cancelled"})


class HiggsfieldError(RuntimeError):
    pass


class McpUnavailable(HiggsfieldError):
    """MCP transport not usable in this process — caller should try HTTP."""


# Optional injectable executor for Cursor agents:
#   register_mcp_executor(fn) where fn(kind, payload) -> dict with
#   request_id / job_id and result_url or local_path.
_MCP_EXECUTOR: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None


def register_mcp_executor(
    fn: Callable[[str, dict[str, Any]], dict[str, Any]] | None,
) -> None:
    """Register or clear the MCP-side generate callback (agent process only)."""
    global _MCP_EXECUTOR
    _MCP_EXECUTOR = fn


def http_allowed() -> bool:
    """Open API Key wallet is opt-in — default off so Plan/MCP credits are used."""
    load_project_env()
    flag = (os.environ.get("HIGGSFIELD_ALLOW_HTTP") or "").strip().lower()
    return flag in {"1", "true", "yes", "on"}


def finalize_http_preflight() -> tuple[bool, str]:
    """
    Vorbedingung Finalize (Open API): HIGGSFIELD_ALLOW_HTTP freigeschaltet + API-Key.
    Returns (ok, message). message is empty when ok.
    """
    load_project_env()
    missing: list[str] = []
    if not http_allowed():
        missing.append("HIGGSFIELD_ALLOW_HTTP=1")
    if not api_key():
        missing.append("HIGGSFIELD_API_KEY")
    if not missing:
        return True, ""
    return (
        False,
        "Finalize braucht "
        + " und ".join(missing)
        + " — kein stiller FFmpeg-Upscale-Fallback.",
    )


def require_finalize_http_ready() -> None:
    """Hard-stop before Finalize when HTTP opt-in or API key is missing."""
    ok, message = finalize_http_preflight()
    if not ok:
        raise HiggsfieldError(message)


def transport_order(*, prefer_http: bool = False) -> list[str]:
    """
    Default: MCP only (Plan credits via Cursor/inbox).
    HTTP only when HIGGSFIELD_ALLOW_HTTP=1 (and optionally prefer_http).
    HIGGSFIELD_TRANSPORT_ORDER can override, but http is stripped unless allowed.
    """
    load_project_env()
    raw = (os.environ.get("HIGGSFIELD_TRANSPORT_ORDER") or "").strip()
    if raw:
        order = [p.strip().lower() for p in raw.split(",") if p.strip()]
    elif prefer_http and http_allowed():
        order = ["http", "mcp"]
    elif http_allowed():
        order = ["mcp", "http"]
    else:
        order = ["mcp"]
    if not http_allowed():
        order = [t for t in order if t != "http"]
    return order or ["mcp"]


def mcp_bearer() -> str | None:
    """OAuth bearer for direct MCP HTTP (Plan-Credits wallet).

    Prefer a live token from ``higgsfield_mcp_oauth`` (refresh when near expiry),
    then fall back to ``HIGGSFIELD_MCP_BEARER`` in the environment / ``.env``.
    """
    load_project_env()
    try:
        from .higgsfield_mcp_oauth import get_access_token

        oauth_token = get_access_token(refresh_if_needed=True)
        if oauth_token:
            return oauth_token
    except Exception:  # noqa: BLE001 — never block MCP path on oauth module issues
        pass
    val = (os.environ.get("HIGGSFIELD_MCP_BEARER") or "").strip()
    return val or None


def mcp_available() -> bool:
    """MCP path: HTTP client and/or inbox bridge (never Open-API USD)."""
    return True


_MCP_TOOL_CACHE: set[str] | None = None


def clear_mcp_tool_cache() -> None:
    global _MCP_TOOL_CACHE
    _MCP_TOOL_CACHE = None


def mcp_tool_names(*, force_refresh: bool = False) -> set[str]:
    """
    List tool names from Higgsfield MCP (tools/list).
    Requires MCP bearer; caches for the process lifetime.
    """
    global _MCP_TOOL_CACHE
    load_project_env()
    if _MCP_TOOL_CACHE is not None and not force_refresh:
        return set(_MCP_TOOL_CACHE)
    bearer = mcp_bearer()
    if not bearer:
        _MCP_TOOL_CACHE = set()
        return set()
    try:
        client = McpHttpClient(MCP_URL, bearer=bearer)
        client.initialize()
        names = client.list_tool_names()
        _MCP_TOOL_CACHE = set(names)
        return set(names)
    except Exception as exc:  # noqa: BLE001
        logger.warning("MCP tools/list fehlgeschlagen: %s", exc)
        _MCP_TOOL_CACHE = set()
        return set()


def seed_audio_available() -> bool:
    """
    True when Higgsfield Seed Audio can run via Loop's MCP client
    (``generate_audio`` tool present after initialize).
    """
    load_project_env()
    if not mcp_bearer():
        return False
    tools = mcp_tool_names()
    return "generate_audio" in tools


def mcp_wait_seconds(kind: str) -> float:
    load_project_env()
    env = (os.environ.get("HIGGSFIELD_MCP_WAIT_SECONDS") or "").strip()
    if env:
        try:
            return max(0.0, float(env))
        except ValueError:
            pass
    return float(_DEFAULT_MCP_WAIT.get(kind, 300.0))


def configured() -> bool:
    """True if MCP inbox path is available, or HTTP is allowed and keyed."""
    if mcp_available():
        return True
    return http_allowed() and bool(api_key())


def _with_transport_fallback(
    *,
    kind: str,
    mcp_fn: Callable[[], Path],
    http_fn: Callable[[], Path],
    prefer_http: bool = False,
) -> Path:
    """Try transports in order. HTTP is skipped unless HIGGSFIELD_ALLOW_HTTP=1."""
    errors: list[str] = []
    order = transport_order(prefer_http=prefer_http)
    for transport in order:
        try:
            if transport == "mcp":
                path = mcp_fn()
                _note_transport(kind, "mcp")
                return path
            if transport == "http":
                if not http_allowed():
                    errors.append("http: HIGGSFIELD_ALLOW_HTTP nicht gesetzt")
                    continue
                if not api_key():
                    raise HiggsfieldError("HTTP-Transport: kein API-Key")
                path = http_fn()
                _note_transport(kind, "http")
                return path
            errors.append(f"Unbekannter Transport: {transport}")
        except McpUnavailable as exc:
            errors.append(f"mcp: {exc}")
            # Do NOT fall through to HTTP unless explicitly allowed in order
            continue
        except HiggsfieldError as exc:
            msg = str(exc)
            if transport == "mcp":
                errors.append(f"mcp: {msg}")
                continue
            if transport == "http" and "not_enough_credits" in msg.lower():
                errors.append(f"http: {msg}")
                continue
            raise
        except Exception as exc:  # noqa: BLE001
            if transport == "mcp":
                errors.append(f"mcp: {type(exc).__name__}: {exc}")
                continue
            raise
    hint = (
        " MCP-Inbox: meta/mcp_inbox/<kind>.request.json — Cursor-Agent mit Higgsfield-MCP "
        "füllt *.result.json. Open-API nur mit HIGGSFIELD_ALLOW_HTTP=1."
    )
    raise HiggsfieldError(
        f"Kein Transport erfolgreich für {kind}. Versuche: "
        + " | ".join(errors)
        + hint
    )


_LAST_TRANSPORT: dict[str, str] = {}


def _note_transport(kind: str, name: str) -> None:
    _LAST_TRANSPORT[kind] = name


def last_transport(kind: str | None = None) -> dict[str, str] | str | None:
    if kind:
        return _LAST_TRANSPORT.get(kind)
    return dict(_LAST_TRANSPORT)


def api_key() -> str | None:
    load_project_env()
    for name in ("HIGGSFIELD_API_KEY", "HF_KEY", "HF_CREDENTIALS"):
        val = (os.environ.get(name) or "").strip()
        if val and ":" in val:
            return val
    key = (os.environ.get("HF_API_KEY") or "").strip()
    secret = (os.environ.get("HF_API_SECRET") or "").strip()
    if key and secret:
        return f"{key}:{secret}"
    # Single opaque key without colon — still try
    for name in ("HIGGSFIELD_API_KEY", "HF_KEY"):
        val = (os.environ.get(name) or "").strip()
        if val:
            return val
    return None


def _headers() -> dict[str, str]:
    key = api_key()
    if not key:
        raise HiggsfieldError(
            "Kein Higgsfield-Key (HIGGSFIELD_API_KEY / HF_KEY = KEY_ID:KEY_SECRET)"
        )
    return {
        "Authorization": f"Key {key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _client(timeout: float = 60.0) -> httpx.Client:
    return httpx.Client(base_url=BASE_URL, headers=_headers(), timeout=timeout)


def list_models() -> dict[str, Any]:
    with _client() as client:
        r = client.get("/models")
        r.raise_for_status()
        return r.json()


def generate_upload_url(content_type: str) -> dict[str, Any]:
    with _client() as client:
        r = client.post(
            "/files/generate-upload-url",
            json={"content_type": content_type},
        )
        if r.status_code >= 400:
            raise HiggsfieldError(f"Upload-URL fehlgeschlagen: {r.status_code} {r.text[:400]}")
        return r.json()


def upload_file(path: Path) -> str:
    """Upload local media; return public_url for model inputs."""
    path = Path(path)
    ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    if path.suffix.lower() == ".png":
        ctype = "image/png"
    elif path.suffix.lower() in {".jpg", ".jpeg"}:
        ctype = "image/jpeg"
    elif path.suffix.lower() == ".webp":
        ctype = "image/webp"
    elif path.suffix.lower() == ".mp4":
        ctype = "video/mp4"
    elif path.suffix.lower() == ".wav":
        ctype = "audio/wav"

    meta = generate_upload_url(ctype)
    upload_url = meta["upload_url"]
    public_url = meta["public_url"]
    upload_headers = dict(meta.get("upload_headers") or {})
    # Do NOT send API Authorization to the storage host
    data = path.read_bytes()
    with httpx.Client(timeout=120.0) as client:
        put = client.put(upload_url, content=data, headers=upload_headers)
        if put.status_code >= 400:
            raise HiggsfieldError(
                f"Datei-Upload fehlgeschlagen: {put.status_code} {put.text[:400]}"
            )
    return public_url


def submit(model: str, payload: dict[str, Any]) -> dict[str, Any]:
    with _client() as client:
        r = client.post(f"/{model}", json=payload)
        if r.status_code >= 400:
            raise HiggsfieldError(f"Submit {model} → {r.status_code}: {r.text[:600]}")
        return r.json()


def status(request_id: str) -> dict[str, Any]:
    with _client() as client:
        r = client.get(f"/requests/{request_id}/status")
        if r.status_code >= 400:
            raise HiggsfieldError(f"Status {request_id} → {r.status_code}: {r.text[:400]}")
        return r.json()


def wait(
    request_id: str,
    *,
    poll_seconds: float = 3.0,
    timeout_seconds: float = 600.0,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        last = status(request_id)
        st = str(last.get("status") or "").lower()
        if st in TERMINAL:
            if st != "completed":
                raise HiggsfieldError(
                    f"Job {request_id} endete mit status={st}: {last}"
                )
            return last
        time.sleep(poll_seconds)
    raise HiggsfieldError(f"Timeout warte auf {request_id}; letzter Status: {last}")


def download_url(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180.0, follow_redirects=True) as client:
        r = client.get(url)
        r.raise_for_status()
        dest.write_bytes(r.content)
    return dest


def _image_url_from_status(result: dict[str, Any]) -> str:
    images = result.get("images") or []
    if images and isinstance(images[0], dict) and images[0].get("url"):
        return str(images[0]["url"])
    # Some payloads nest under output
    output = result.get("output") or {}
    images = output.get("images") or []
    if images and images[0].get("url"):
        return str(images[0]["url"])
    raise HiggsfieldError(f"Kein Bild-URL in Status: {list(result.keys())}")


def _video_url_from_status(result: dict[str, Any]) -> str:
    video = result.get("video")
    if isinstance(video, dict) and video.get("url"):
        return str(video["url"])
    if isinstance(video, str) and video.startswith("http"):
        return video
    output = result.get("output") or {}
    video = output.get("video")
    if isinstance(video, dict) and video.get("url"):
        return str(video["url"])
    raise HiggsfieldError(f"Kein Video-URL in Status: {list(result.keys())}")


def resolve_image_model(theme: Theme) -> str:
    """MCP / logical image model id (default Nano Banana 2.1)."""
    alias = (theme.image_model or DEFAULT_IMAGE_MODEL).strip() or DEFAULT_IMAGE_MODEL
    return IMAGE_MODEL_ALIASES.get(alias, alias)


def mcp_image_model_id(theme: Theme | None = None, *, model: str | None = None) -> str:
    """Model id passed to MCP generate_image (Nano Banana 2.1; Soul remapped away)."""
    raw = (model or (theme.image_model if theme else None) or DEFAULT_IMAGE_MODEL).strip()
    mid = (raw or DEFAULT_IMAGE_MODEL).strip() or DEFAULT_IMAGE_MODEL
    # Legacy Soul must not run for Loop stills — wrong look vs. scene prompt.
    if mid.startswith("soul") or mid in {"soul_cinematic", "soul_standard"}:
        return DEFAULT_IMAGE_MODEL
    return mid


def mcp_check_resolution(resolution: str | None, *, model: str) -> str:
    """
    Banana MCP accepts 1k/2k/4k. Default scene stills use 4k.
    """
    res = (resolution or SCENE_OPTION_RESOLUTION).strip() or SCENE_OPTION_RESOLUTION
    mid = (model or "").lower()
    if mid.startswith("nano_banana"):
        low = res.lower()
        if low in {"4k", "2160p"}:
            return "4k"
        if low in {"1080p", "2k"}:
            return "2k"
        if low in {"480p", "540p", "720p", "1k"}:
            return "1k"
        return "4k"
    return res


def resolve_video_model(theme: Theme) -> str:
    alias = theme.video_model
    return VIDEO_MODEL_ALIASES.get(alias, alias)


def _mcp_inbox_dir(run_dir: Path) -> Path:
    d = run_dir / "meta" / "mcp_inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _invalidate_mcp_inbox_slot(run_dir: Path, kind: str) -> None:
    """
    Drop stale inbox request/result/media for one slot (e.g. loop, scene_option_2).
    Prevents reclaiming a previous scene's Seedance clip mid-pipeline.
    """
    inbox = _mcp_inbox_dir(run_dir)
    key = (kind or "").strip()
    if not key:
        return
    for name in (
        f"{key}.request.json",
        f"{key}.result.json",
        f"{key}.bin",
    ):
        try:
            (inbox / name).unlink(missing_ok=True)
        except OSError:
            pass


def _claim_mcp_inbox(run_dir: Path, kind: str, out: Path) -> dict[str, Any] | None:
    """
    If an agent already dropped meta/mcp_inbox/<kind>.result.json (+ media), claim it.
    Result JSON: {request_id, result_url?, local_path?}

    Refuses results older than the current request file — those belong to a
    previous Seedance/scene call and cause Fremdbild / wrong-clip reclaim.
    """
    inbox = _mcp_inbox_dir(run_dir)
    result_path = inbox / f"{kind}.result.json"
    if not result_path.exists():
        return None
    request_path = inbox / f"{kind}.request.json"
    try:
        if request_path.exists():
            if result_path.stat().st_mtime + 0.05 < request_path.stat().st_mtime:
                # Stale result from before this request — do not reclaim.
                return None
    except OSError:
        pass
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    src = data.get("local_path")
    url = data.get("result_url")
    if src and Path(src).is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(Path(src).read_bytes())
        return data
    if url:
        download_url(str(url), out)
        return data
    media = inbox / f"{kind}.bin"
    if media.is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(media.read_bytes())
        return data
    return None


def _write_mcp_request(run_dir: Path, kind: str, payload: dict[str, Any]) -> Path:
    inbox = _mcp_inbox_dir(run_dir)
    path = inbox / f"{kind}.request.json"
    path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return path


def _parse_sse_jsonrpc(body: str) -> dict[str, Any] | None:
    """Extract the last JSON-RPC message from an SSE body."""
    last: dict[str, Any] | None = None
    for block in body.split("\n\n"):
        data_lines = [
            ln[5:].strip()
            for ln in block.splitlines()
            if ln.startswith("data:")
        ]
        if not data_lines:
            continue
        raw = "\n".join(data_lines).strip()
        if not raw or raw == "[DONE]":
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(msg, dict) and ("result" in msg or "error" in msg or "id" in msg):
            last = msg
    return last


def _tool_result_text(result: Any) -> str:
    """Flatten MCP tools/call result into searchable text."""
    chunks: list[str] = []
    if isinstance(result, dict):
        content = result.get("content")
        if isinstance(content, list):
            for item in content:
                if isinstance(item, dict):
                    if item.get("type") == "text" and item.get("text"):
                        chunks.append(str(item["text"]))
                    elif "json" in item:
                        chunks.append(json.dumps(item["json"]))
                    else:
                        chunks.append(json.dumps(item))
                else:
                    chunks.append(str(item))
        structured = result.get("structuredContent") or result.get("structured_content")
        if structured is not None:
            chunks.append(json.dumps(structured))
        if not chunks:
            chunks.append(json.dumps(result))
    else:
        chunks.append(str(result))
    return "\n".join(chunks)


def _first_uuid(text: str) -> str | None:
    m = _UUID_RE.search(text or "")
    return m.group(0) if m else None


def _first_media_url(text: str) -> str | None:
    for m in _URL_RE.finditer(text or ""):
        url = m.group(0).rstrip(").,;\"'")
        if any(
            ext in url.lower()
            for ext in (
                ".png",
                ".jpg",
                ".jpeg",
                ".webp",
                ".mp4",
                ".webm",
                ".wav",
                ".mp3",
            )
        ):
            return url
        if "cloudfront.net" in url or "higgsfield" in url:
            return url
    return None


def _iter_json_objects(text: str) -> list[dict[str, Any]]:
    """Best-effort JSON object scrape from MCP tool text."""
    out: list[dict[str, Any]] = []
    raw = text or ""
    for line in raw.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            data = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            out.append(data)
    # Whole-text fallback (single blob)
    start = raw.find("{")
    while start >= 0:
        depth = 0
        for i in range(start, len(raw)):
            ch = raw[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    chunk = raw[start : i + 1]
                    try:
                        data = json.loads(chunk)
                    except json.JSONDecodeError:
                        break
                    if isinstance(data, dict) and data not in out:
                        out.append(data)
                    break
        start = raw.find("{", start + 1)
    return out


def _mcp_job_status_from_text(text: str, job_id: str) -> str | None:
    """Extract per-job status from jobs_wait text (JSON or CSV row)."""
    jid = (job_id or "").lower()
    if not jid:
        return None
    for blob in _iter_json_objects(text):
        jobs = blob.get("jobs")
        if not isinstance(jobs, list):
            continue
        for row in jobs:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("job_id") or "").lower()
            if rid == jid or (rid and rid in jid) or (jid and jid in rid):
                st = str(row.get("status") or "").strip().lower()
                if st:
                    return st
    for line in (text or "").splitlines():
        if jid not in line.lower():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and jid in parts[1].lower():
            st = parts[2].strip().lower()
            if st in TERMINAL or st in {"queued", "in_progress", "pending"}:
                return st
    return None


def _mcp_job_error_from_text(text: str, job_id: str) -> str | None:
    jid = (job_id or "").lower()
    for blob in _iter_json_objects(text):
        jobs = blob.get("jobs")
        if not isinstance(jobs, list):
            continue
        for row in jobs:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("job_id") or "").lower()
            if rid != jid and not (rid and jid and (rid in jid or jid in rid)):
                continue
            err = row.get("error") or row.get("message")
            if err:
                return str(err).strip()
    # CSV row: index,job_id,status,type,model,short_id,error...
    for line in (text or "").splitlines():
        if jid not in line.lower():
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 7 and jid in parts[1].lower():
            err = ",".join(parts[6:]).strip()
            if err:
                return err
    return None


class McpHttpClient:
    """Minimal Streamable-HTTP MCP client (JSON-RPC) against MCP_URL."""

    def __init__(self, url: str = MCP_URL, *, bearer: str | None = None) -> None:
        self.url = url
        self.bearer = bearer
        self.session_id: str | None = None
        self._rpc_id = 0

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.bearer:
            headers["Authorization"] = f"Bearer {self.bearer}"
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        return headers

    def _next_id(self) -> int:
        self._rpc_id += 1
        return self._rpc_id

    def _post(
        self, payload: dict[str, Any], *, timeout: float = 60.0
    ) -> tuple[int, dict[str, str], str]:
        with httpx.Client(timeout=timeout) as client:
            res = client.post(self.url, headers=self._headers(), json=payload)
        hdrs = {k.lower(): v for k, v in res.headers.items()}
        return res.status_code, hdrs, res.text

    def _decode_response(
        self, status: int, headers: dict[str, str], body: str
    ) -> dict[str, Any]:
        if status == 401:
            raise McpUnavailable(
                "MCP HTTP 401 Unauthorized — HIGGSFIELD_MCP_BEARER setzen "
                f"(OAuth Bearer für {self.url})."
            )
        if status >= 400:
            raise McpUnavailable(f"MCP HTTP {status}: {body[:400]}")
        sid = headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        ctype = (headers.get("content-type") or "").lower()
        msg: dict[str, Any] | None = None
        if "text/event-stream" in ctype or body.lstrip().startswith("event:"):
            msg = _parse_sse_jsonrpc(body)
        else:
            try:
                parsed = json.loads(body) if body.strip() else {}
            except json.JSONDecodeError as exc:
                raise McpUnavailable(
                    f"MCP-Antwort kein JSON: {body[:300]}"
                ) from exc
            if isinstance(parsed, dict):
                msg = parsed
        if not isinstance(msg, dict):
            raise McpUnavailable(f"Leere/ungültige MCP-Antwort: {body[:300]}")
        if msg.get("error"):
            err = msg["error"]
            raise McpUnavailable(f"MCP JSON-RPC error: {err}")
        return msg

    def initialize(self) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "loop-pipeline", "version": "0.1.0"},
            },
        }
        status, headers, body = self._post(payload, timeout=45.0)
        msg = self._decode_response(status, headers, body)
        # Required notification after initialize
        note = {
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        }
        try:
            self._post(note, timeout=15.0)
        except Exception as exc:  # noqa: BLE001
            logger.debug("MCP initialized notification: %s", exc)
        return msg.get("result") or {}

    def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout: float = 120.0
    ) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        status, headers, body = self._post(payload, timeout=timeout)
        msg = self._decode_response(status, headers, body)
        return msg.get("result")

    def list_tool_names(self) -> list[str]:
        """Return MCP tool names from ``tools/list`` (after initialize)."""
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/list",
            "params": {},
        }
        status, headers, body = self._post(payload, timeout=60.0)
        msg = self._decode_response(status, headers, body)
        result = msg.get("result") or {}
        tools = result.get("tools") if isinstance(result, dict) else None
        if not isinstance(tools, list):
            return []
        names: list[str] = []
        for tool in tools:
            if isinstance(tool, dict) and tool.get("name"):
                names.append(str(tool["name"]))
        return names

    def wait_job(
        self,
        job_id: str,
        *,
        timeout_seconds: float,
        poll_window: int = 15,
    ) -> dict[str, Any]:
        """Poll jobs_wait until terminal or timeout.

        ``nsfw`` / ``failed`` / cancel end immediately — do not wait out the
        full timeout (summary text often contains ``completed: 0``).
        """
        deadline = time.monotonic() + timeout_seconds
        last_text = ""
        while time.monotonic() < deadline:
            window = min(poll_window, max(1, int(deadline - time.monotonic())))
            result = self.call_tool(
                "jobs_wait",
                {
                    "jobs": [{"index": 0, "job_id": job_id}],
                    "timeout_seconds": window,
                },
                timeout=float(window) + 30.0,
            )
            text = _tool_result_text(result)
            last_text = text
            low = text.lower()
            st = _mcp_job_status_from_text(text, job_id)
            if st in TERMINAL and st != "completed":
                err = _mcp_job_error_from_text(text, job_id) or text[:400]
                raise HiggsfieldError(f"MCP-Job {job_id} {st}: {err}")
            url = _first_media_url(text)
            all_terminal = (
                "all_terminal: true" in low
                or "all_terminal:true" in low.replace(" ", "")
            )
            completed = st == "completed" or (
                '"status": "completed"' in low
                or "status:completed" in low.replace(" ", "")
            )
            if "in_progress" in low and not all_terminal and not completed:
                time.sleep(2.0)
                continue
            if url and (completed or all_terminal or "failed" not in low):
                if all_terminal and st in TERMINAL and st != "completed":
                    err = _mcp_job_error_from_text(text, job_id) or text[:400]
                    raise HiggsfieldError(f"MCP-Job {job_id} {st}: {err}")
                return {"job_id": job_id, "result_url": url, "raw_text": text}
            if all_terminal and not url:
                err = _mcp_job_error_from_text(text, job_id) or text[:400]
                raise HiggsfieldError(
                    f"MCP-Job {job_id} terminal ohne Ergebnis"
                    + (f" ({st})" if st else "")
                    + f": {err}"
                )
            time.sleep(2.0)
        raise McpUnavailable(
            f"MCP-Job {job_id} Timeout nach {timeout_seconds:.0f}s. "
            f"Letzter Stand: {last_text[:400]}"
        )


def _mcp_upload_local_image(client: McpHttpClient, path: Path) -> str:
    """Upload local image via MCP media_upload + PUT + media_confirm → media_id."""
    path = Path(path)
    if not path.is_file():
        raise McpUnavailable(f"Scene-Datei fehlt für MCP-Upload: {path}")
    ctype = "image/png" if path.suffix.lower() == ".png" else (
        mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    )
    result = client.call_tool(
        "media_upload",
        {"filename": path.name, "content_type": ctype},
        timeout=60.0,
    )
    text = _tool_result_text(result)
    media_id = _first_uuid(text)
    # Prefer explicit upload URL from tool text
    upload_url = None
    for m in _URL_RE.finditer(text):
        cand = m.group(0).rstrip(").,;\"'")
        if "upload" in cand or "X-Amz-" in cand or "amazonaws" in cand:
            upload_url = cand
            break
    if not media_id:
        raise McpUnavailable(f"media_upload ohne media_id: {text[:400]}")
    if not upload_url:
        # Fallback: parse curl command style single quotes
        m = re.search(r"curl[^']+'([^']+)'", text)
        if m:
            upload_url = m.group(1)
    if not upload_url:
        raise McpUnavailable(f"media_upload ohne upload_url: {text[:400]}")
    with httpx.Client(timeout=120.0) as http:
        put = http.put(
            upload_url,
            content=path.read_bytes(),
            headers={"Content-Type": ctype},
        )
    if put.status_code >= 400:
        raise McpUnavailable(
            f"MCP media PUT fehlgeschlagen: {put.status_code} {put.text[:200]}"
        )
    client.call_tool(
        "media_confirm",
        {"type": "image", "media_id": media_id},
        timeout=60.0,
    )
    return media_id


def is_mcp_connection_drop(exc: BaseException) -> bool:
    """True for transport drops. Job failure and auth errors stay terminal."""
    if isinstance(exc, HiggsfieldError):
        return False
    if isinstance(exc, (httpx.TransportError, ConnectionError, TimeoutError)):
        return True
    text = str(exc).lower()
    if "mcp-job" in text or "nsfw" in text or "401" in text:
        return False
    needles = (
        "connection reset",
        "connection aborted",
        "connection refused",
        "forcibly closed",
        "10054",
        "10053",
        "broken pipe",
        "remoteprotocol",
        "server disconnected",
        "timed out",
        "timeout",
        "eof occurred",
    )
    return any(token in text for token in needles)


def _seedance_job_id_path(payload: dict[str, Any]) -> Path | None:
    save_as = str(payload.get("save_as") or "").strip()
    if not save_as:
        return None
    return Path(save_as).parent.parent / "meta" / "seedance_draft_request_id.txt"


def _seedance_job_id_from_payload(payload: dict[str, Any]) -> str:
    path = _seedance_job_id_path(payload)
    if path is None or not path.is_file():
        return ""
    raw = path.read_text(encoding="utf-8").strip()
    return _first_uuid(raw) or ""


def _persist_seedance_job_id(payload: dict[str, Any], job_id: str) -> None:
    path = _seedance_job_id_path(payload)
    if path is None or not job_id:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(job_id + "\n", encoding="utf-8")


def _mcp_client() -> McpHttpClient:
    bearer = mcp_bearer()
    if not bearer:
        raise McpUnavailable(
            "Kein HIGGSFIELD_MCP_BEARER — MCP-HTTP übersprungen, Inbox-Fallback."
        )
    client = McpHttpClient(MCP_URL, bearer=bearer)
    client.initialize()
    return client


def _submit_seedance_draft(
    client: McpHttpClient, args: dict[str, Any], payload: dict[str, Any]
) -> str:
    last: BaseException | None = None
    for attempt in range(1, SEEDANCE_MCP_CONNECTION_ATTEMPTS + 1):
        try:
            submitted = client.call_tool("generate_video", args, timeout=180.0)
            text = _tool_result_text(submitted)
            job_id = _first_uuid(text)
            if not job_id:
                raise McpUnavailable(f"generate_video ohne job_id: {text[:400]}")
            _persist_seedance_job_id(payload, job_id)
            return job_id
        except Exception as exc:  # noqa: BLE001
            last = exc
            if not is_mcp_connection_drop(exc) or attempt >= SEEDANCE_MCP_CONNECTION_ATTEMPTS:
                raise
            logger.warning(
                "Seedance MCP submit drop %s/%s: %s",
                attempt,
                SEEDANCE_MCP_CONNECTION_ATTEMPTS,
                exc,
            )
            client = _mcp_client()
    raise McpUnavailable(f"Seedance-MCP submit fehlgeschlagen: {last}")


def _wait_seedance_job(
    client: McpHttpClient, job_id: str, wait_s: float
) -> dict[str, Any]:
    last: BaseException | None = None
    for attempt in range(1, SEEDANCE_MCP_CONNECTION_ATTEMPTS + 1):
        try:
            return client.wait_job(job_id, timeout_seconds=wait_s)
        except Exception as exc:  # noqa: BLE001
            last = exc
            if not is_mcp_connection_drop(exc) or attempt >= SEEDANCE_MCP_CONNECTION_ATTEMPTS:
                raise
            logger.warning(
                "Seedance MCP wait drop %s/%s job=%s: %s",
                attempt,
                SEEDANCE_MCP_CONNECTION_ATTEMPTS,
                job_id,
                exc,
            )
            client = _mcp_client()
    raise McpUnavailable(f"Seedance-MCP wait fehlgeschlagen: {last}")


def _resume_seedance_wait(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    client = _mcp_client()
    wait_s = mcp_wait_seconds("loop")
    done = _wait_seedance_job(client, job_id, wait_s)
    return {
        "request_id": job_id,
        "job_id": job_id,
        "result_url": done.get("result_url"),
        "transport": "mcp_http",
        "model": payload.get("model") or "seedance_2_5",
    }


def _default_mcp_http_executor(
    kind: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """
    Call Higgsfield MCP over HTTP (Plan credits). Never uses Open API Key wallet.
    Requires HIGGSFIELD_MCP_BEARER (OAuth). Raises McpUnavailable on auth/transport errors.
    """
    bearer = mcp_bearer()
    if not bearer:
        raise McpUnavailable(
            "Kein HIGGSFIELD_MCP_BEARER — MCP-HTTP übersprungen, Inbox-Fallback."
        )
    client = McpHttpClient(MCP_URL, bearer=bearer)
    client.initialize()
    wait_s = mcp_wait_seconds(kind if kind in _DEFAULT_MCP_WAIT else "scene")

    if kind == "scene" or str(kind).startswith("scene"):
        model_id = mcp_image_model_id(model=str(payload.get("model") or ""))
        args = {
            "params": {
                "model": model_id,
                "prompt": payload.get("prompt") or "",
                "aspect_ratio": payload.get("aspect_ratio") or "16:9",
                "count": 1,
            },
            "context": "Loop pipeline scene still via MCP HTTP (Nano Banana 2.1)",
        }
        quality = payload.get("quality")
        resolution = payload.get("resolution")
        mapped = mcp_check_resolution(
            str(resolution) if resolution is not None else None, model=model_id
        )
        if quality and str(quality) in {"1.5k", "2k"}:
            args["params"]["quality"] = str(quality)
        elif mapped:
            args["params"]["resolution"] = mapped
        seed = payload.get("seed")
        if seed is not None:
            try:
                args["params"]["seed"] = int(seed)
            except (TypeError, ValueError):
                pass
        submitted = client.call_tool("generate_image", args, timeout=120.0)
        text = _tool_result_text(submitted)
        job_id = _first_uuid(text)
        if not job_id:
            raise McpUnavailable(f"generate_image ohne job_id: {text[:400]}")
        done = client.wait_job(job_id, timeout_seconds=wait_s)
        return {
            "request_id": job_id,
            "job_id": job_id,
            "result_url": done.get("result_url"),
            "transport": "mcp_http",
            "model": args["params"]["model"],
        }

    if kind in ("loop", "seedance", "thumbnail", "finalize"):
        if kind == "thumbnail" or str(kind).startswith("thumbnail"):
            # YouTube thumb via Banana (+ optional scene still as reference).
            model_id = str(payload.get("model") or DEFAULT_IMAGE_MODEL)
            args: dict[str, Any] = {
                "params": {
                    "model": model_id,
                    "prompt": payload.get("prompt") or "",
                    "aspect_ratio": payload.get("aspect_ratio") or "16:9",
                    "count": 1,
                },
                "context": "Loop pipeline YouTube thumbnail via MCP",
            }
            resolution = payload.get("resolution")
            mapped = mcp_check_resolution(
                str(resolution) if resolution is not None else "2k",
                model=model_id,
            )
            if mapped:
                args["params"]["resolution"] = mapped
            seed = payload.get("seed")
            if seed is not None:
                try:
                    args["params"]["seed"] = int(seed)
                except (TypeError, ValueError):
                    pass
            scene_path = payload.get("scene_path")
            if scene_path and Path(str(scene_path)).is_file():
                media_id = _mcp_upload_local_image(client, Path(str(scene_path)))
                args["params"]["medias"] = [
                    {"value": media_id, "role": "image"},
                ]
            submitted = client.call_tool("generate_image", args, timeout=180.0)
            text = _tool_result_text(submitted)
            job_id = _first_uuid(text)
            if not job_id:
                raise McpUnavailable(f"generate_image ohne job_id: {text[:400]}")
            done = client.wait_job(job_id, timeout_seconds=wait_s)
            return {
                "request_id": job_id,
                "job_id": job_id,
                "result_url": done.get("result_url"),
                "transport": "mcp_http",
                "model": model_id,
            }

        # Finalize existing 480p draft → 1080p (or 4k) via draft_job_id.
        draft_job_id = str(payload.get("draft_job_id") or "").strip()
        if kind == "finalize" or draft_job_id:
            if not draft_job_id:
                raise McpUnavailable("finalize braucht draft_job_id")
            fin_res = str(payload.get("resolution") or "1080p").strip() or "1080p"
            args = {
                "params": {
                    "model": payload.get("model") or "seedance_2_5",
                    "draft_job_id": draft_job_id,
                    "resolution": fin_res,
                    "draft": False,
                    "generate_audio": bool(payload.get("generate_audio", True)),
                },
                "context": "Loop pipeline Seedance finalize-draft via MCP",
            }
            submitted = client.call_tool("generate_video", args, timeout=180.0)
            text = _tool_result_text(submitted)
            job_id = _first_uuid(text)
            if not job_id:
                raise McpUnavailable(
                    f"generate_video finalize ohne job_id: {text[:400]}"
                )
            done = client.wait_job(job_id, timeout_seconds=wait_s)
            return {
                "request_id": job_id,
                "job_id": job_id,
                "result_url": done.get("result_url"),
                "transport": "mcp_http",
                "model": args["params"]["model"],
            }

        medias: list[dict[str, str]] = []
        scene_path = payload.get("scene_path")
        if scene_path:
            media_id = _mcp_upload_local_image(client, Path(str(scene_path)))
            medias.append({"value": media_id, "role": "start_image"})
            medias.append({"value": media_id, "role": "end_image"})
        args = {
            "params": {
                "model": payload.get("model") or "seedance_2_5",
                "mode": payload.get("mode") or "omni_reference",
                "prompt": payload.get("prompt") or "",
                "aspect_ratio": payload.get("aspect_ratio") or "16:9",
                "duration": int(payload.get("duration") or 10),
                "draft": bool(payload.get("draft", True)),
                "generate_audio": bool(payload.get("generate_audio", True)),
            },
            "context": "Loop pipeline Seedance draft via MCP HTTP",
        }
        if medias:
            args["params"]["medias"] = medias
        job_id = _seedance_job_id_from_payload(payload)
        if not job_id:
            job_id = _submit_seedance_draft(client, args, payload)
        done = _wait_seedance_job(client, job_id, wait_s)
        return {
            "request_id": job_id,
            "job_id": job_id,
            "result_url": done.get("result_url"),
            "transport": "mcp_http",
            "model": args["params"]["model"],
        }

    if kind in ("audio", "seed_audio"):
        # MCP generate_audio — Seed Audio 1.0 (ambience / SFX / TTS).
        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            raise McpUnavailable("generate_audio braucht einen Prompt")
        args = {
            "params": {
                "model": payload.get("model") or "seed_audio",
                "prompt": prompt,
                "format": payload.get("format") or "wav",
            },
            "context": payload.get("context")
            or "Loop pipeline Seed Audio via MCP generate_audio",
        }
        sample_rate = payload.get("sample_rate")
        if sample_rate is not None:
            try:
                args["params"]["sample_rate"] = int(sample_rate)
            except (TypeError, ValueError):
                pass
        wait_s = mcp_wait_seconds("audio")
        submitted = client.call_tool("generate_audio", args, timeout=120.0)
        text = _tool_result_text(submitted)
        job_id = _first_uuid(text)
        if not job_id:
            raise McpUnavailable(f"generate_audio ohne job_id: {text[:400]}")
        done = client.wait_job(job_id, timeout_seconds=wait_s)
        return {
            "request_id": job_id,
            "job_id": job_id,
            "result_url": done.get("result_url"),
            "transport": "mcp_http",
            "model": args["params"]["model"],
        }

    raise McpUnavailable(f"Unbekannter MCP-Kind: {kind}")


def _ensure_default_mcp_executor() -> None:
    """Wire HTTP MCP client as default executor if nothing else is registered."""
    global _MCP_EXECUTOR
    if _MCP_EXECUTOR is None:
        _MCP_EXECUTOR = _default_mcp_http_executor


def _apply_executor_result(
    result: dict[str, Any], out: Path
) -> dict[str, Any]:
    url = result.get("result_url")
    local = result.get("local_path")
    if local and Path(local).is_file():
        out.parent.mkdir(parents=True, exist_ok=True)
        if Path(local).resolve() != out.resolve():
            out.write_bytes(Path(local).read_bytes())
    elif url:
        download_url(str(url), out)
    else:
        raise HiggsfieldError(
            f"MCP-Executor lieferte keine Media: {result}"
        )
    return result


def _poll_mcp_inbox(
    run_dir: Path, kind: str, out: Path, *, wait_s: float
) -> dict[str, Any]:
    from .job_runtime import JobCancelled, _active_job_id, is_job_cancelled

    job_id = _active_job_id()
    deadline = time.time() + wait_s
    while time.time() < deadline:
        if job_id and is_job_cancelled(job_id):
            raise JobCancelled("Abgebrochen")
        claimed = _claim_mcp_inbox(run_dir, kind, out)
        if claimed:
            return claimed
        time.sleep(2.0)
    raise McpUnavailable(
        f"MCP-Auftrag wartet auf Cursor/Higgsfield-MCP "
        f"({kind}.request.json, {wait_s:.0f}s Timeout). "
        f"Kein Open-API-Fallback — Plan-Credits statt API-USD. "
        f"MCP_URL={MCP_URL}"
    )


def _invoke_mcp(
    kind: str,
    payload: dict[str, Any],
    run_dir: Path,
    out: Path,
    *,
    allow_inbox_claim: bool = True,
    inbox_key: str | None = None,
) -> dict[str, Any]:
    """
    MCP path (never Open-API USD):
      1) optionally claim existing inbox result (skip when regenerating)
      2) call registered executor (default: HTTP MCP client → MCP_URL)
      3) on HTTP/auth failure: write inbox request + poll (agent bridge fallback)
    HIGGSFIELD_ALLOW_HTTP only gates the separate Open API transport, not this path.

    inbox_key: separate slot (e.g. scene_option_2) so multi-option gens do not
    reclaim the same scene.result.json and copy one image three times.
    """
    _ensure_default_mcp_executor()
    key = (inbox_key or kind).strip() or kind

    if allow_inbox_claim:
        claimed = _claim_mcp_inbox(run_dir, key, out)
        if claimed:
            return claimed
    else:
        # Regenerating: drop stale result so poll-fallback cannot reclaim it.
        _invalidate_mcp_inbox_slot(run_dir, key)

    # Always persist the request for observability / agent fallback
    req_path = _write_mcp_request(run_dir, key, payload)
    wait_s = mcp_wait_seconds(kind if kind in _DEFAULT_MCP_WAIT else "scene")
    http_errors: list[str] = []

    if _MCP_EXECUTOR is not None:
        try:
            result = _MCP_EXECUTOR(kind, payload)
            applied = _apply_executor_result(result, out)
            # Mirror success into inbox for debugging / re-claim (unique key)
            inbox = _mcp_inbox_dir(run_dir)
            (inbox / f"{key}.result.json").write_text(
                json.dumps(
                    {
                        "request_id": applied.get("request_id")
                        or applied.get("job_id")
                        or str(uuid.uuid4()),
                        "result_url": applied.get("result_url"),
                        "local_path": str(out),
                        "transport": applied.get("transport") or "mcp_executor",
                        "inbox_key": key,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            return applied
        except McpUnavailable as exc:
            http_errors.append(str(exc))
            logger.warning(
                "MCP-HTTP fehlgeschlagen (%s/%s) — Inbox-Fallback: %s",
                kind,
                key,
                exc,
            )
        except Exception as exc:  # noqa: BLE001
            http_errors.append(f"{type(exc).__name__}: {exc}")
            logger.warning(
                "MCP-Executor Fehler (%s/%s) — Inbox-Fallback: %s",
                kind,
                key,
                exc,
            )

    # Seedance draft: a drop must not fall into a silent inbox wait.
    # A saved job UUID means Higgsfield registered the request — resume wait only.
    if kind in ("loop", "seedance") and http_errors:
        saved = _seedance_job_id_from_payload(payload)
        if saved:
            try:
                resumed = _resume_seedance_wait(saved, payload)
                applied = _apply_executor_result(resumed, out)
                return applied
            except Exception as exc:  # noqa: BLE001
                raise McpUnavailable(
                    "Seedance-MCP-Verbindung abgebrochen nach Job-Registrierung "
                    f"{saved}. Kein Inbox-Warten. {exc}"
                ) from exc
        raise McpUnavailable(
            "Seedance-MCP-Verbindung abgebrochen, bevor Higgsfield eine Job-UUID "
            "geliefert hat. Request ist nicht registriert. "
            + " | ".join(http_errors)
        )

    # Fallback: agent / Cursor fills inbox while we poll
    try:
        return _poll_mcp_inbox(run_dir, key, out, wait_s=wait_s)
    except McpUnavailable as exc:
        detail = f"{exc}"
        if http_errors:
            detail = (
                "MCP-HTTP: "
                + " | ".join(http_errors)
                + f" — danach Inbox: {exc} (request={req_path.name})"
            )
        raise McpUnavailable(detail) from exc


# Scene stills: Nano Banana 2.1 ×3 variants at 4K (MCP: 1k|2k|4k).
SCENE_OPTION_RESOLUTION = "4k"
SCENE_OPTION_COUNT = 3

# Distinct framing cues + seeds (niche-agnostic — style from niches.image_style).
SCENE_OPTION_VARIANTS: tuple[tuple[str, str, int], ...] = (
    (
        "Warm Close",
        "VARIATION A (verbindlich, visuell anders): wärmeres Licht, engerer Ausschnitt "
        "auf das Ankerobjekt, weniger Randfläche. ",
        10421,
    ),
    (
        "Wide Cool",
        "VARIATION B (verbindlich, visuell anders): kühlere Stimmung, weiterer Bildausschnitt, "
        "ruhigere Komposition. ",
        20422,
    ),
    (
        "Anchor Focus",
        "VARIATION C (verbindlich, visuell anders): Nahaufnahme des Ankerobjekts, "
        "Umgebung weich im Hintergrund. ",
        30423,
    ),
)

# YouTube thumbnails: Banana 2.1 ×3 from scene still (2k — punchy, cheaper than 4k).
THUMBNAIL_RESOLUTION = "2k"
THUMBNAIL_OPTION_COUNT = 3
THUMBNAIL_OPTION_VARIANTS: tuple[tuple[str, str, int], ...] = (
    (
        "A · Warm Punch",
        "VARIATION A (verbindlich, YouTube-Thumb): warmer glow, tight crop on the anchor, "
        "bold readable mood, little empty margin, clickable sleep-thumbnail punch. ",
        41421,
    ),
    (
        "B · Cool Depth",
        "VARIATION B (verbindlich, YouTube-Thumb): cooler depth, richer shadows, "
        "clear single focal point, calmer palette without neon. ",
        51422,
    ),
    (
        "C · Anchor Close",
        "VARIATION C (verbindlich, YouTube-Thumb): extreme close on the anchor object, "
        "soft background, maximum subject readability at mobile size. ",
        61423,
    ),
)


def generate_scene_still(
    manifest: RunManifest,
    theme: Theme,
    *,
    force: bool = False,
    prefer_http: bool = False,
    out_path: Path | None = None,
    prompt_suffix: str = "",
    prompt_prefix: str = "",
    resolution: str | None = None,
    seed: int | None = None,
    inbox_key: str | None = None,
    model: str | None = None,
) -> Path:
    """Generate or reuse a scene still via MCP (Nano Banana 2.1 default).

    Default out is raw/scene_still.png. Choice-step passes distinct
    out_path / prompt_prefix / seed / inbox_key at 4K.
    force=True skips reclaiming a prior inbox result (avoids identical copies).

    Open HTTP has no Banana slug — scene generation does not fall back to Soul.
    """
    del prefer_http  # Scene path is MCP-only (Banana).
    run_dir = Path(manifest.run_dir)
    out = Path(out_path) if out_path is not None else (run_dir / "raw" / "scene_still.png")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not force:
        return out

    from .prompt_builder import prompts_for_generation

    base_prompt = prompts_for_generation(run_dir, theme)["scene"]
    prefix = (prompt_prefix or "").strip()
    suffix = (prompt_suffix or "").strip()
    prompt = base_prompt
    if prefix:
        prompt = f"{prefix}{prompt}"
    if suffix:
        prompt = f"{prompt.rstrip()} {suffix}".strip()
    res = (resolution or SCENE_OPTION_RESOLUTION).strip() or SCENE_OPTION_RESOLUTION
    mcp_model = mcp_image_model_id(theme, model=model)
    mapped_res = mcp_check_resolution(res, model=mcp_model)
    slot = (inbox_key or "scene").strip() or "scene"
    mcp_payload: dict[str, Any] = {
        "model": mcp_model,
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "resolution": mapped_res,
        "check_resolution": res,
        "save_as": str(out),
        "inbox_key": slot,
    }
    if seed is not None:
        mcp_payload["seed"] = int(seed)

    # force → never reclaim stale scene.result.json into a new option path
    result = _invoke_mcp(
        "scene",
        mcp_payload,
        run_dir,
        out,
        allow_inbox_claim=not force,
        inbox_key=slot,
    )
    request_id = str(result.get("request_id") or result.get("job_id") or "mcp-scene")
    (run_dir / "meta" / "scene_request_id.txt").write_text(
        request_id + "\n", encoding="utf-8"
    )
    manifest.jobs.append(
        JobRecord(
            job_id=request_id,
            kind="scene",
            model=mcp_model,
            status="completed",
            result_url=result.get("result_url"),
            local_path=str(out),
            prompt=prompt,
        )
    )
    record_asset(
        manifest,
        path=out,
        kind="scene",
        source="higgsfield_mcp",
        prompt=prompt,
        model=mcp_model,
        settings=mcp_payload,
        inputs={},
        request_id=request_id,
    )
    write_provenance_sidecar(manifest)
    from .ffmpeg_ops import ensure_image_aspect_16x9

    ensure_image_aspect_16x9(out)
    return out


_THUMB_CAPTION_FILLER = frozenset(
    {
        "zum",
        "zur",
        "zu",
        "und",
        "oder",
        "für",
        "mit",
        "ohne",
        "the",
        "a",
        "an",
        "and",
        "or",
        "for",
        "with",
        "of",
        "to",
        "sleep",
        "schlafen",
        "schlafe",
        "ambience",
        "ambient",
        "video",
        "nacht",
        "night",
        "deep",
        "tief",
        "entspannen",
        "relaxation",
        "study",
        "no",
        "ads",
        "midroll",
    }
)


def thumbnail_caption_words(
    *,
    topic: str = "",
    title: str = "",
    niche_label: str = "",
) -> str:
    """
    2–4 themenbezogene Wörter fürs Titelbild (aus Nische/Thema).
    Keine generischen Auto-Phrasen wie „Tiefschlaf jetzt“.
    """
    import re

    def _tokens(raw: str) -> list[str]:
        parts = re.findall(r"[A-Za-zÄÖÜäöüß0-9]+|&|\+", raw or "")
        out: list[str] = []
        for p in parts:
            if p in {"&", "+"}:
                if out and out[-1] != "&":
                    out.append("&")
                continue
            if p.casefold() in _THUMB_CAPTION_FILLER:
                continue
            out.append(p)
        # Drop trailing lone &
        while out and out[-1] == "&":
            out.pop()
        return out

    for candidate in (niche_label, title, topic):
        words = _tokens(candidate)
        if len(words) >= 2:
            return " ".join(words[:4])
        if len(words) == 1:
            # Try to pair with next source
            for other in (title, topic, niche_label):
                if other == candidate:
                    continue
                extra = _tokens(other)
                extra = [w for w in extra if w.casefold() != words[0].casefold()]
                if extra:
                    return " ".join((words + extra)[:4])
            return words[0]
    fallback = _tokens(f"{niche_label} {title} {topic}")
    if fallback:
        return " ".join(fallback[:4])
    return "Cozy Night"


def generate_thumbnail_variants(
    manifest: RunManifest,
    theme: Theme,
    *,
    force: bool = True,
    scene_path: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Three YouTube thumbs via Nano Banana 2.1 with scene still as reference.

    Uses ``meta/thumbnail_prompt.txt`` (via prompts_for_generation). Overlay text
    is 2–4 words derived from niche/topic (baked into the image prompt).
    FFmpeg warm/contrast/close is fallback only when MCP fails for a slot.
    """
    from .prompt_builder import prompts_for_generation
    from . import niches as niches_mod
    from .run_payload import media_url as _media_url
    from .run_store import wizard_bag
    from .wizard_config import wizard_get

    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    scene = Path(scene_path) if scene_path else (raw / "scene_still.png")
    if not scene.is_file():
        for cand in sorted(raw.glob("scene_option_*.png")):
            scene = cand
            break
    if not scene.is_file():
        raise HiggsfieldError(
            "Kein Szenenbild für Thumbnail — zuerst Szene erzeugen."
        )

    prompts = prompts_for_generation(run_dir, theme)
    base_prompt = (prompts.get("thumbnail") or theme.thumbnail_prompt or "").strip()
    if not base_prompt:
        base_prompt = (
            f"YouTube thumbnail still for {theme.title_de or theme.title or manifest.topic}, "
            "16:9, strong still, calm composition, clear anchor focus, no people."
        )

    wizard = wizard_bag(manifest)
    niche_id = str(wizard_get(wizard, "nicheId") or "").strip()
    niche = niches_mod.get_niche(niche_id) if niche_id else None
    niche_label = str((niche or {}).get("label_de") or "").strip()
    caption = thumbnail_caption_words(
        topic=manifest.topic or "",
        title=theme.title_de or theme.title or "",
        niche_label=niche_label,
    )
    text_clause = (
        f' TEXT ON IMAGE (binding): render exactly these {len(caption.split())} words '
        f'large and readable, integrated into the composition (not a flat sticker): '
        f'"{caption}". No other text, no logos, no long sentences.'
    )
    ref_clause = (
        " Use the attached reference still as the scene base — keep subject identity "
        "and setting, restyle for a clickable YouTube thumbnail."
    )

    mcp_model = mcp_image_model_id(theme)
    mapped_res = mcp_check_resolution(THUMBNAIL_RESOLUTION, model=mcp_model)
    thumbs: list[dict[str, Any]] = []
    (run_dir / "meta").mkdir(parents=True, exist_ok=True)
    (run_dir / "meta" / "thumbnail_caption.txt").write_text(
        caption + "\n", encoding="utf-8"
    )

    for i, (label, prefix, seed) in enumerate(THUMBNAIL_OPTION_VARIANTS, start=1):
        dest = raw / f"thumb_variant_{i}.png"
        prompt = f"{prefix}{base_prompt.rstrip()}{ref_clause}{text_clause}".strip()
        inbox_key = f"thumbnail_option_{i}"
        used_mcp = False
        try:
            mcp_payload: dict[str, Any] = {
                "model": mcp_model,
                "prompt": prompt,
                "aspect_ratio": "16:9",
                "resolution": mapped_res or THUMBNAIL_RESOLUTION,
                "scene_path": str(scene),
                "seed": int(seed),
                "save_as": str(dest),
            }
            result = _invoke_mcp(
                "thumbnail",
                mcp_payload,
                run_dir,
                dest,
                allow_inbox_claim=not force,
                inbox_key=inbox_key,
            )
            request_id = str(
                result.get("request_id") or result.get("job_id") or f"mcp-thumb-{i}"
            )
            used_mcp = True
            manifest.jobs.append(
                JobRecord(
                    job_id=request_id,
                    kind="thumbnail",
                    model=mcp_model,
                    status="completed",
                    result_url=result.get("result_url"),
                    local_path=str(dest),
                    prompt=prompt,
                )
            )
            record_asset(
                manifest,
                path=dest,
                kind="thumbnail",
                source="higgsfield_mcp",
                prompt=prompt,
                model=mcp_model,
                settings={
                    "variant": i,
                    "label": label,
                    "caption": caption,
                    "resolution": mapped_res or THUMBNAIL_RESOLUTION,
                },
                inputs={"scene": str(scene)},
                request_id=request_id,
            )
        except (McpUnavailable, HiggsfieldError) as exc:
            logger.warning(
                "Thumbnail MCP Variante %s fehlgeschlagen — FFmpeg-Fallback: %s",
                i,
                exc,
            )
            from . import ffmpeg_ops

            preset = ("warm", "contrast", "close")[i - 1]
            ffmpeg_ops.make_thumbnail_variant(
                scene, dest, preset=preset, text=caption
            )
            manifest.notes.append(
                f"thumbnail_variant_{i}: ffmpeg fallback ({preset}) after MCP: {exc}"
            )

        if not dest.exists():
            raise HiggsfieldError(f"Thumbnail-Variante {i} fehlt nach Generate")
        try:
            bust = int(dest.stat().st_mtime)
        except OSError:
            bust = i
        thumbs.append(
            {
                "id": f"thumb-{i}",
                "label": label,
                "file": f"raw/thumb_variant_{i}.png",
                "url": _media_url(manifest.run_id, f"raw/thumb_variant_{i}.png"),
                "preset": "banana" if used_mcp else ("warm", "contrast", "close")[i - 1],
                "caption": caption,
                "cache_bust": bust,
                "is_sample": False,
                "source": "higgsfield_mcp" if used_mcp else "ffmpeg_fallback",
            }
        )

    # Canonical selection default = variant 1
    shutil.copy2(raw / "thumb_variant_1.png", raw / "thumbnail.png")
    out_dir = run_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(raw / "thumb_variant_1.png", out_dir / "thumbnail.png")
    write_provenance_sidecar(manifest)
    return thumbs


def _seed_audio_scene_bits(manifest: RunManifest, theme: Theme) -> list[str]:
    """Short scene keywords for Seed Audio — no look-essay, no path notes."""
    bits: list[str] = []
    run_dir = Path(manifest.run_dir)
    prompts_path = run_dir / "meta" / "prompts.json"
    if prompts_path.is_file():
        try:
            pdata = json.loads(prompts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pdata = {}
        slots = pdata.get("slots") if isinstance(pdata, dict) else None
        if isinstance(slots, dict):
            for key in ("geraeusche", "schauplatz", "motiv"):
                val = str(slots.get(key) or "").strip()
                if val:
                    bits.append(val[:80])
    niche = str(manifest.theme_id or theme.id or "").replace("-", " ").strip()
    if niche:
        bits.append(niche[:60])
    topic = (manifest.topic or theme.title_de or theme.title or "").strip()
    if topic:
        bits.append(topic[:80])
    # De-dupe, keep order
    seen: set[str] = set()
    out: list[str] = []
    for b in bits:
        key = b.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(b)
    return out[:4]


def _seed_audio_prompt(manifest: RunManifest, theme: Theme, prompt: str | None) -> str:
    """Build a short ambience/SFX prompt for Seed Audio (no speech).

    Keep it short and literal. Long look/marketing copy + notes/paths has
    triggered MCP ``nsfw`` false positives.
    """
    custom = (prompt or "").strip()
    if custom:
        return custom
    scene = ", ".join(_seed_audio_scene_bits(manifest, theme)) or "calm night garden"
    return (
        "Soft continuous sleep ambient soundscape only. "
        "No speech, no vocals, no melody, no drums, no abrupt hits. "
        f"Scene: {scene}. "
        "Prefer gentle wind, quiet garden night, soft room tone."
    )


def generate_seed_audio(
    manifest: RunManifest,
    theme: Theme,
    *,
    prompt: str | None = None,
    force: bool = False,
    out_path: Path | None = None,
) -> Path:
    """
    Generate ambience/SFX via Higgsfield MCP ``generate_audio`` (model ``seed_audio``).

    MCP-only (Plan credits) — not the Open API Key wallet.
    Writes ``raw/sfx_seed_audio.wav`` and mirrors to ``raw/sfx_clip.wav`` for assemble.
    """
    if not seed_audio_available():
        raise McpUnavailable(
            "Seed Audio nicht verfügbar — MCP-Bearer fehlt oder "
            "Tool generate_audio nicht in tools/list."
        )
    run_dir = Path(manifest.run_dir)
    out = (
        Path(out_path)
        if out_path is not None
        else (run_dir / "raw" / "sfx_seed_audio.wav")
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and not force:
        return out

    text_prompt = _seed_audio_prompt(manifest, theme, prompt)
    mcp_payload: dict[str, Any] = {
        "model": "seed_audio",
        "prompt": text_prompt,
        "format": "wav",
        "sample_rate": 48000,
        "context": "Loop pipeline ambient Seed Audio (MCP generate_audio)",
        "save_as": str(out),
    }

    # Ensure executor is wired (initialize happens inside call).
    _ensure_default_mcp_executor()
    result = _invoke_mcp(
        "audio",
        mcp_payload,
        run_dir,
        out,
        allow_inbox_claim=not force,
        inbox_key="audio",
    )
    request_id = str(result.get("request_id") or result.get("job_id") or "mcp-audio")
    (run_dir / "meta" / "seed_audio_request_id.txt").write_text(
        request_id + "\n", encoding="utf-8"
    )
    # Assemble looks for sfx_*.wav — keep a stable clip name too.
    clip = run_dir / "raw" / "sfx_clip.wav"
    if out.exists() and out.resolve() != clip.resolve():
        clip.write_bytes(out.read_bytes())
    if clip.exists():
        from .ffmpeg_ops import make_loopable_audio_stem

        make_loopable_audio_stem(clip, clip, crossfade_seconds=0.45)
    manifest.jobs.append(
        JobRecord(
            job_id=request_id,
            kind="audio",
            model="seed_audio",
            status="completed",
            result_url=result.get("result_url"),
            local_path=str(out),
            prompt=text_prompt,
        )
    )
    record_asset(
        manifest,
        path=out,
        kind="sfx",
        source="higgsfield_mcp",
        prompt=text_prompt,
        model="seed_audio",
        settings=mcp_payload,
        inputs={},
        request_id=request_id,
    )
    write_provenance_sidecar(manifest)
    return out


def generate_seedance_draft(
    manifest: RunManifest,
    theme: Theme,
    *,
    scene_path: Path | None = None,
    force: bool = False,
    prefer_http: bool = False,
    scene_id: str | None = None,
) -> Path:
    """Generate Seedance draft — MCP first, then HTTP (draft:true → 480p).

    First and last frame must match (SSIM >= 0.65). A failing clip is
    quarantined and regenerated once. A second fail aborts.
    Never reclaim a prior loop.result.json when force=True (scene re-pick /
    explicit regenerate) — that would replay the wrong scene's video.
    """
    from .loop_endpoint import (
        LOOP_ENDPOINT_MAX_ATTEMPTS,
        endpoint_failed,
        quarantine_rejected_loops,
    )

    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "loop.mp4"
    last_msg = ""
    for attempt in range(1, LOOP_ENDPOINT_MAX_ATTEMPTS + 1):
        use_force = bool(force) or attempt > 1
        if out.exists() and not use_force:
            path = out
        else:
            path = _generate_seedance_draft_once(
                manifest,
                theme,
                scene_path=scene_path,
                prefer_http=prefer_http,
                scene_id=scene_id,
            )
        qc = _report_loop_endpoint_warning(manifest, path)
        if not endpoint_failed(qc):
            return path
        last_msg = str(qc.get("message") or "Loop-Endpunkt verletzt")
        quarantine_rejected_loops(run_dir)
        logger.warning(
            "Seedance loop endpoint fail attempt %s/%s: %s",
            attempt,
            LOOP_ENDPOINT_MAX_ATTEMPTS,
            last_msg,
        )
    raise HiggsfieldError(
        f"{last_msg} Clip verworfen nach dem ersten Draft und einem Retry — "
        "erster und letzter Frame müssen übereinstimmen (SSIM >= 0.65)."
    )


def _generate_seedance_draft_once(
    manifest: RunManifest,
    theme: Theme,
    *,
    scene_path: Path | None = None,
    prefer_http: bool = False,
    scene_id: str | None = None,
) -> Path:
    """One Seedance draft write. Endpoint gate lives in generate_seedance_draft."""
    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "loop.mp4"

    scene = scene_path or (run_dir / "raw" / "scene_still.png")
    if not scene.exists():
        raise HiggsfieldError(f"Szene fehlt: {scene}")
    from .ffmpeg_ops import ensure_image_aspect_16x9

    ensure_image_aspect_16x9(scene)

    from .prompt_builder import prompts_for_generation
    from .wizard_config import wizard_get

    wizard_bag = (manifest.research or {}).get("wizard") or {}
    selected = (scene_id or "").strip() or str(
        wizard_get(wizard_bag, "sceneSelected") or ""
    ).strip()

    # Always drop stale loop inbox before a new Seedance call — even when
    # force=False (missing loop.mp4). Otherwise poll-fallback reclaims an old
    # loop.result.json and the wrong scene appears mid-video / as the clip.
    _invalidate_mcp_inbox_slot(run_dir, "loop")
    stale_id = run_dir / "meta" / "seedance_draft_request_id.txt"
    if stale_id.exists():
        stale_id.unlink()

    prompt = prompts_for_generation(run_dir, theme)["seedance"]
    duration = int(theme.video_duration_seconds or 10)
    http_model = resolve_video_model(theme)
    mcp_payload = {
        "model": "seedance_2_5",
        "mode": "omni_reference",
        "prompt": prompt,
        "duration": duration,
        "draft": True,
        "generate_audio": True,
        "scene_path": str(scene),
        "scene_id": selected or None,
        "save_as": str(out),
    }

    def via_mcp() -> Path:
        # Never reclaim stale loop.result.json — always generate for current scene.
        result = _invoke_mcp(
            "loop",
            mcp_payload,
            run_dir,
            out,
            allow_inbox_claim=False,
        )
        raw_id = str(result.get("request_id") or result.get("job_id") or "")
        request_id = _first_uuid(raw_id) or _first_uuid(json.dumps(result)) or raw_id
        if not request_id or request_id in {"mcp-loop", "mcp-scene"}:
            raise HiggsfieldError(
                "MCP Seedance-Draft ohne echte Job-UUID — "
                "Finalize-Draft (1080p) wäre danach unmöglich. "
                f"Rohantwort: {str(result)[:400]}"
            )
        (run_dir / "meta" / "seedance_draft_request_id.txt").write_text(
            request_id + "\n", encoding="utf-8"
        )
        manifest.jobs.append(
            JobRecord(
                job_id=request_id,
                kind="loop",
                model="seedance_2_5",
                status="completed",
                result_url=result.get("result_url"),
                local_path=str(out),
                prompt=prompt,
            )
        )
        record_asset(
            manifest,
            path=out,
            kind="loop",
            source="higgsfield_mcp",
            prompt=prompt,
            model="seedance_2_5",
            settings=mcp_payload,
            inputs={
                "scene": str(scene),
                "scene_id": selected or None,
            },
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out

    def via_http() -> Path:
        public_url = upload_file(scene)
        payload: dict[str, Any] = {
            "prompt": prompt,
            "image_url": public_url,
            "end_image_url": public_url,
            "duration": duration,
            "draft": True,
            "generate_audio": True,
            "output_format": "mp4",
        }
        submitted = submit(http_model, payload)
        request_id = str(submitted.get("request_id") or "")
        if not request_id:
            raise HiggsfieldError(f"Kein request_id: {submitted}")
        (run_dir / "meta" / "seedance_draft_request_id.txt").write_text(
            request_id + "\n", encoding="utf-8"
        )
        result = wait(request_id, timeout_seconds=900.0)
        url = _video_url_from_status(result)
        download_url(url, out)
        manifest.jobs.append(
            JobRecord(
                job_id=request_id,
                kind="loop",
                model=http_model,
                status="completed",
                result_url=url,
                local_path=str(out),
                prompt=prompt,
            )
        )
        record_asset(
            manifest,
            path=out,
            kind="loop",
            source="higgsfield_http",
            prompt=prompt,
            model=http_model,
            settings=payload,
            inputs={
                "image_url": public_url,
                "scene": str(scene),
                "scene_id": selected or None,
            },
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out

    return _with_transport_fallback(
        kind="loop", mcp_fn=via_mcp, http_fn=via_http, prefer_http=prefer_http
    )


def _report_loop_endpoint_warning(manifest: RunManifest, video: Path) -> dict[str, Any]:
    """
    After Seedance: compare first vs last frame. Persist QC + note.
    Fail (SSIM < 0.65) is logged as error; generate_seedance_draft then
    quarantines the clip and retries or aborts. Warn band stays a warning.
    """
    from . import ffmpeg_ops

    run_dir = Path(manifest.run_dir)
    work = run_dir / "meta" / "loop_endpoint_frames"
    try:
        qc = ffmpeg_ops.compare_loop_endpoints(Path(video), work_dir=work)
    except Exception as exc:  # noqa: BLE001
        qc = {
            "path": str(video),
            "passed": False,
            "warning": False,
            "severity": "fail",
            "ssim_all": None,
            "min_ssim": ffmpeg_ops.LOOP_ENDPOINT_FAIL_SSIM,
            "fail_ssim": ffmpeg_ops.LOOP_ENDPOINT_FAIL_SSIM,
            "warn_ssim": ffmpeg_ops.LOOP_ENDPOINT_WARN_SSIM,
            "message": f"Loop-Endpunkt-Check fehlgeschlagen: {exc}",
            "basis_note": "measured Seedance draft SSIM ≈ 0.65–0.78; fail<0.65 warn<0.75",
        }
        logger.warning("loop endpoint check error: %s", exc)

    meta_path = run_dir / "meta" / "loop_endpoint_qc.json"
    meta_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path.write_text(json.dumps(qc, indent=2) + "\n", encoding="utf-8")

    msg = str(qc.get("message") or "Loop-Endpunkt-Check ohne Meldung")
    note = f"loop_endpoint: {msg}"
    notes = list(manifest.notes or [])
    if note not in notes:
        notes.append(note)
    manifest.notes = notes
    try:
        from .manifest import save_manifest

        save_manifest(manifest)
    except Exception:  # noqa: BLE001
        pass

    failed = (not qc.get("passed")) or qc.get("severity") == "fail"
    soft = bool(qc.get("warning") or qc.get("severity") == "warn")
    if failed or soft:
        log_status = "error" if failed else "warn"
        if failed:
            logger.error("Seedance loop endpoint fail: %s", msg)
        else:
            logger.warning("Seedance loop endpoint warning: %s", msg)
        # Live Log / Job UI — best-effort (avoid hard dependency cycle).
        try:
            from . import api as loop_api

            with loop_api._JOBS_LOCK:
                active = [
                    jid
                    for jid, j in loop_api.JOBS.items()
                    if j.get("run_id") == manifest.run_id
                    and j.get("status") == "running"
                ]
            for jid in active:
                loop_api._log_pipeline_step(
                    jid,
                    "compare_loop_endpoints",
                    log_status,
                    msg,
                )
                with loop_api._JOBS_LOCK:
                    job = loop_api.JOBS.get(jid)
                    if job is not None and soft and not failed:
                        warns = job.setdefault("warnings", [])
                        if isinstance(warns, list) and msg not in warns:
                            warns.append(msg)
                loop_api._persist_job(jid)
        except Exception:  # noqa: BLE001
            pass
    return qc


def resolve_seedance_draft_id(
    manifest: RunManifest,
    draft_request_id: str | None = None,
) -> str:
    """
    Resolve a real Seedance draft UUID for finalize-draft.
    Rejects placeholders like ``mcp-loop`` that cannot be finalized.
    """
    candidates: list[str] = []
    if draft_request_id:
        candidates.append(str(draft_request_id).strip())
    run_dir = Path(manifest.run_dir)
    id_path = run_dir / "meta" / "seedance_draft_request_id.txt"
    if id_path.is_file():
        candidates.append(id_path.read_text(encoding="utf-8").strip())
    for job in reversed(list(manifest.jobs or [])):
        kind = str(getattr(job, "kind", "") or "")
        job_id = str(getattr(job, "job_id", "") or "").strip()
        if kind in {"loop", "seedance", "loop_draft"} and job_id:
            candidates.append(job_id)
    for entry in reversed(list(getattr(manifest, "provenance", None) or [])):
        kind = str(getattr(entry, "kind", "") or "")
        rid = str(getattr(entry, "request_id", "") or "").strip()
        if kind == "loop" and rid:
            candidates.append(rid)
    # Provenance sidecar may still carry the HTTP draft id
    try:
        prov = run_dir / "meta" / "provenance.json"
        if prov.is_file():
            data = json.loads(prov.read_text(encoding="utf-8"))
            entries = data if isinstance(data, list) else (data.get("assets") or [])
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                if str(entry.get("kind") or "") != "loop":
                    continue
                rid = str(entry.get("request_id") or "").strip()
                if rid:
                    candidates.append(rid)
    except Exception:  # noqa: BLE001
        pass

    placeholders = {"", "mcp-loop", "mcp-scene", "none", "null"}
    for raw in candidates:
        if not raw or raw.casefold() in placeholders:
            continue
        uuid = _first_uuid(raw)
        if uuid:
            return uuid
        if _UUID_RE.fullmatch(raw):
            return raw
    raise HiggsfieldError(
        "Keine gültige Seedance draft_id (UUID) für Finalize. "
        "Draft muss mit draft:true gelaufen sein und "
        "meta/seedance_draft_request_id.txt muss eine echte Job-UUID enthalten "
        "(nicht nur 'mcp-loop')."
    )


def write_loop_1080p_meta(
    run_dir: Path,
    *,
    path: Path,
    native: bool,
    source: str,
    draft_id: str | None = None,
    note: str = "",
) -> Path:
    """Persist how raw/loop_1080p.mp4 was produced (native vs upscale)."""
    meta_dir = Path(run_dir) / "meta"
    meta_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "path": str(path),
        "native": bool(native),
        "source": source,
        "draft_id": draft_id,
        "note": note,
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    try:
        from .ffmpeg_ops import video_stream_size

        w, h = video_stream_size(path)
        payload["width"] = w
        payload["height"] = h
    except Exception:  # noqa: BLE001
        payload["width"] = None
        payload["height"] = None
    out = meta_dir / "loop_1080p.json"
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def read_loop_1080p_meta(run_dir: Path) -> dict[str, Any] | None:
    path = Path(run_dir) / "meta" / "loop_1080p.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _promote_finalized_loop(
    run_dir: Path,
    out: Path,
) -> None:
    """Backup 480p draft and mirror 1080p onto loop.mp4 for legacy readers."""
    import shutil

    loop_main = run_dir / "raw" / "loop.mp4"
    draft_copy = run_dir / "raw" / "loop_draft_480p.mp4"
    if loop_main.exists() and out.resolve() != loop_main.resolve():
        try:
            from .ffmpeg_ops import is_sub_1080_source

            if is_sub_1080_source(loop_main) and not draft_copy.exists():
                shutil.copy2(loop_main, draft_copy)
        except Exception:  # noqa: BLE001
            if not draft_copy.exists():
                shutil.copy2(loop_main, draft_copy)
        shutil.copy2(out, loop_main)


def finalize_seedance_draft(
    manifest: RunManifest,
    *,
    draft_request_id: str | None = None,
    out_name: str = "loop_1080p.mp4",
    resolution: str = "1080p",
) -> Path:
    """
    Finalize a completed Seedance draft to native 1080p.

    Order: MCP ``generate_video`` + ``draft_job_id`` first (Plan credits);
    Open HTTP ``finalize-draft`` only as fallback when MCP fails and
    ``HIGGSFIELD_ALLOW_HTTP=1`` + API key are set.

    Durable artefacts:
      - raw/loop_1080p.mp4  (canonical native 1080 — always kept)
      - raw/loop_draft_480p.mp4 (480p draft backup)
      - raw/loop.mp4        (updated copy of 1080 for legacy readers)
      - meta/loop_1080p.json
    """
    run_dir = Path(manifest.run_dir)
    draft_id = resolve_seedance_draft_id(manifest, draft_request_id)
    (run_dir / "meta").mkdir(parents=True, exist_ok=True)
    (run_dir / "meta" / "seedance_draft_request_id.txt").write_text(
        draft_id + "\n", encoding="utf-8"
    )
    out = run_dir / "raw" / out_name
    fin_res = (resolution or "1080p").strip() or "1080p"
    mcp_payload = {
        "model": "seedance_2_5",
        "draft_job_id": draft_id,
        "resolution": fin_res,
        "generate_audio": True,
        "save_as": str(out),
    }

    mcp_error: Exception | None = None
    try:
        result = _invoke_mcp(
            "finalize",
            mcp_payload,
            run_dir,
            out,
            allow_inbox_claim=False,
            inbox_key="finalize",
        )
        request_id = str(
            result.get("request_id") or result.get("job_id") or ""
        )
        if not request_id:
            raise HiggsfieldError(f"MCP-Finalize ohne job_id: {result}")
        if not out.exists():
            raise HiggsfieldError("MCP-Finalize lieferte keine Datei")
        (run_dir / "meta" / "seedance_finalize_request_id.txt").write_text(
            request_id + "\n", encoding="utf-8"
        )
        _promote_finalized_loop(run_dir, out)
        write_loop_1080p_meta(
            run_dir,
            path=out,
            native=True,
            source="higgsfield_mcp_finalize",
            draft_id=draft_id,
            note=f"seedance_2_5 draft_job_id → {fin_res} (MCP)",
        )
        manifest.jobs.append(
            JobRecord(
                job_id=request_id,
                kind="loop_finalize",
                model="seedance_2_5",
                status="completed",
                result_url=result.get("result_url"),
                local_path=str(out),
            )
        )
        record_asset(
            manifest,
            path=out,
            kind="loop",
            source="higgsfield_mcp",
            model="seedance_2_5",
            settings={
                "draft_job_id": draft_id,
                "resolution": fin_res,
            },
            inputs={"draft_request_id": draft_id},
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out
    except (McpUnavailable, HiggsfieldError) as exc:
        mcp_error = exc
        logger.warning("MCP-Finalize fehlgeschlagen — HTTP-Fallback prüfen: %s", exc)

    # HTTP fallback (Open API wallet)
    require_finalize_http_ready()
    submitted = submit(
        FINALIZE_MODEL,
        {"draft_id": draft_id, "resolution": fin_res},
    )
    request_id = str(submitted.get("request_id") or "")
    if not request_id:
        raise HiggsfieldError(
            f"Kein finalize request_id: {submitted}"
            + (f" (MCP zuvor: {mcp_error})" if mcp_error else "")
        )
    (run_dir / "meta" / "seedance_finalize_request_id.txt").write_text(
        request_id + "\n", encoding="utf-8"
    )
    result = wait(request_id, timeout_seconds=900.0)
    url = _video_url_from_status(result)
    download_url(url, out)
    _promote_finalized_loop(run_dir, out)
    write_loop_1080p_meta(
        run_dir,
        path=out,
        native=True,
        source="higgsfield_http_finalize",
        draft_id=draft_id,
        note=f"{FINALIZE_MODEL} → {fin_res} (HTTP fallback)",
    )
    manifest.jobs.append(
        JobRecord(
            job_id=request_id,
            kind="loop_finalize",
            model=FINALIZE_MODEL,
            status="completed",
            result_url=url,
            local_path=str(out),
        )
    )
    record_asset(
        manifest,
        path=out,
        kind="loop",
        source="higgsfield_http",
        model=FINALIZE_MODEL,
        settings={"draft_id": draft_id, "resolution": fin_res},
        inputs={
            "draft_request_id": draft_id,
            "mcp_error": str(mcp_error) if mcp_error else None,
        },
        request_id=request_id,
    )
    write_provenance_sidecar(manifest)
    return out


def ensure_native_1080_loop(
    manifest: RunManifest,
    *,
    finalize_mode: str = "higgsfield_same_draft",
    allow_ffmpeg_fallback: bool = True,
) -> dict[str, Any]:
    """
    Ensure ``raw/loop_1080p.mp4`` exists for assemble/final-loop/full.

    Order:
      1) Existing native loop_1080p.mp4
      2) loop.mp4 already ≥1080 (legacy finalize moved file) → restore copy
      3) Higgsfield finalize-draft when mode requests it
      4) Optional FFmpeg upscale into loop_1080p.mp4 (marked non-native)
    """
    import shutil

    from .ffmpeg_ops import (
        encode_unit_1080p_video_only,
        is_sub_1080_source,
        video_stream_size,
    )

    run_dir = Path(manifest.run_dir)
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    out_1080 = raw / "loop_1080p.mp4"
    loop_main = raw / "loop.mp4"
    mode = (finalize_mode or "higgsfield_same_draft").strip() or "higgsfield_same_draft"

    def _ok_native(path: Path, source: str, note: str = "") -> dict[str, Any]:
        write_loop_1080p_meta(
            run_dir, path=path, native=True, source=source, note=note
        )
        w, h = video_stream_size(path)
        return {
            "path": path,
            "source": source,
            "native": True,
            "note": note,
            "width": w,
            "height": h,
            "finalize_mode": mode,
        }

    # 1) Durable native artefact
    if out_1080.exists() and not is_sub_1080_source(out_1080):
        meta = read_loop_1080p_meta(run_dir) or {}
        return _ok_native(
            out_1080,
            str(meta.get("source") or "loop_1080p_existing"),
            note=str(meta.get("note") or "existing native loop_1080p.mp4"),
        )

    # 2) Legacy: finalize used to move 1080p onto loop.mp4 and delete loop_1080p
    if loop_main.exists() and not is_sub_1080_source(loop_main):
        shutil.copy2(loop_main, out_1080)
        return _ok_native(
            out_1080,
            "loop_mp4_restored",
            note="Restored loop_1080p.mp4 from already-1080 loop.mp4 (legacy finalize)",
        )

    finalize_error: Exception | None = None
    if mode == "higgsfield_same_draft":
        # MCP finalize first; HTTP+Key only inside finalize_seedance_draft fallback.
        try:
            finalized = finalize_seedance_draft(manifest, out_name="loop_1080p.mp4")
            if finalized.exists() and not is_sub_1080_source(finalized):
                if finalized.resolve() != out_1080.resolve():
                    shutil.copy2(finalized, out_1080)
                return _ok_native(
                    out_1080,
                    "higgsfield_finalize",
                    note="finalize-draft 1080p (MCP oder HTTP)",
                )
            raise HiggsfieldError(
                f"Finalize lieferte keine native 1080p-Datei: {finalized}"
            )
        except Exception as exc:  # noqa: BLE001
            msg = str(exc)
            # Missing HTTP after MCP failed: never silent upscale.
            if (
                "HIGGSFIELD_ALLOW_HTTP" in msg
                or "HIGGSFIELD_API_KEY" in msg
                or "kein stiller FFmpeg" in msg.lower()
            ):
                raise
            finalize_error = exc
            if not allow_ffmpeg_fallback:
                raise
    elif mode == "local_ffmpeg_1080p":
        # Expliziter Opt-in: direkt lokaler 1080p-Pfad (kein Finalize).
        allow_ffmpeg_fallback = True

    # 4) FFmpeg upscale — nur bei Opt-in / allow_ffmpeg_fallback nach echtem Finalize-Fehler
    if mode == "higgsfield_same_draft" and not allow_ffmpeg_fallback:
        if finalize_error:
            raise finalize_error
        raise HiggsfieldError(
            "Finalize (higgsfield_same_draft) ohne Ergebnis und ohne "
            "FFmpeg-Upscale-Freigabe."
        )
    src = loop_main if loop_main.exists() else None
    if src is None:
        for name in ("loop_draft_480p.mp4", "video_loop.mp4", "clip.mp4"):
            cand = raw / name
            if cand.exists():
                src = cand
                break
    if src is None or not src.exists():
        msg = "Kein Loop-Video für 1080p-Pfad (raw/loop.mp4 fehlt)."
        if finalize_error:
            msg = f"{msg} Finalize ebenfalls fehlgeschlagen: {finalize_error}"
        raise HiggsfieldError(msg)

    encode_unit_1080p_video_only(src, out_1080)
    note = "FFmpeg lanczos upscale → loop_1080p.mp4 (nicht native)"
    if finalize_error:
        note = f"{note}; Finalize: {finalize_error}"
    write_loop_1080p_meta(
        run_dir,
        path=out_1080,
        native=False,
        source="ffmpeg_upscale",
        note=note,
    )
    w, h = video_stream_size(out_1080)
    return {
        "path": out_1080,
        "source": "ffmpeg_upscale",
        "native": False,
        "note": note,
        "width": w,
        "height": h,
        "finalize_mode": "local_ffmpeg_1080p",
        "finalize_error": str(finalize_error) if finalize_error else None,
    }


def generate_assets(
    manifest: RunManifest,
    theme: Theme,
    *,
    force_scene: bool = False,
    force_loop: bool = False,
    finalize: bool = False,
    prefer_http: bool = False,
) -> dict[str, Any]:
    """
    Scene → Seedance draft → optional finalize.
    Default: MCP only (Plan credits). HTTP only with HIGGSFIELD_ALLOW_HTTP=1.
    Reuses existing raw files unless force_* is set.
    """
    if not configured():
        raise HiggsfieldError(
            "Kein Higgsfield-Transport — MCP-Inbox oder "
            "HIGGSFIELD_ALLOW_HTTP=1 + API-Key"
        )
    if prefer_http and http_allowed() and not api_key():
        raise HiggsfieldError(
            "Open API Key fehlt (HIGGSFIELD_API_KEY), obwohl HTTP gewünscht."
        )

    scene = generate_scene_still(
        manifest, theme, force=force_scene, prefer_http=prefer_http
    )
    loop = generate_seedance_draft(
        manifest,
        theme,
        scene_path=scene,
        force=force_loop,
        prefer_http=prefer_http,
    )
    finalized = None
    if finalize:
        require_finalize_http_ready()
        finalized = finalize_seedance_draft(manifest)

    return {
        "scene": str(scene),
        "loop": str(loop),
        "finalized": str(finalized) if finalized else None,
        "transports": last_transport(),
        "transport_order": transport_order(prefer_http=prefer_http),
        "http_allowed": http_allowed(),
        "jobs": [j.model_dump() for j in manifest.jobs[-3:]],
    }


# Default: pipeline speaks MCP over HTTP (Plan credits). Open API remains opt-in.
_ensure_default_mcp_executor()
