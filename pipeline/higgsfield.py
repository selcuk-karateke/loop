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
# How long to wait for an agent to drop meta/mcp_inbox/<kind>.result.json
_DEFAULT_MCP_WAIT = {"scene": 300.0, "loop": 900.0, "thumbnail": 300.0}
_UUID_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
_URL_RE = re.compile(r"https://[^\s\"'<>]+")

IMAGE_MODEL_ALIASES = {
    "soul_cinematic": "higgsfield-ai/soul/standard",
    "soul_standard": "higgsfield-ai/soul/standard",
    "soul_v2": "higgsfield-ai/soul/v2/standard",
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


def seed_audio_available() -> bool:
    """
    True when Higgsfield Seed Audio can be invoked through the Loop MCP/HTTP path.

    Catalog lists Seed Audio 1.0, but this client's MCP executor only wires
    scene / Seedance / thumbnail — no seed_audio tool yet. Keep False until wired.
    """
    return False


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
    alias = theme.image_model
    return IMAGE_MODEL_ALIASES.get(alias, alias)


def resolve_video_model(theme: Theme) -> str:
    alias = theme.video_model
    return VIDEO_MODEL_ALIASES.get(alias, alias)


def _mcp_inbox_dir(run_dir: Path) -> Path:
    d = run_dir / "meta" / "mcp_inbox"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _claim_mcp_inbox(run_dir: Path, kind: str, out: Path) -> dict[str, Any] | None:
    """
    If an agent already dropped meta/mcp_inbox/<kind>.result.json (+ media), claim it.
    Result JSON: {request_id, result_url?, local_path?}
    """
    inbox = _mcp_inbox_dir(run_dir)
    result_path = inbox / f"{kind}.result.json"
    if not result_path.exists():
        return None
    data = json.loads(result_path.read_text(encoding="utf-8"))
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
        if any(ext in url.lower() for ext in (".png", ".jpg", ".jpeg", ".webp", ".mp4", ".webm")):
            return url
        if "cloudfront.net" in url or "higgsfield" in url:
            return url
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

    def wait_job(
        self,
        job_id: str,
        *,
        timeout_seconds: float,
        poll_window: int = 15,
    ) -> dict[str, Any]:
        """Poll jobs_wait until terminal or timeout."""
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
            if "failed" in low and job_id.lower() in low and "completed" not in low:
                raise HiggsfieldError(f"MCP-Job {job_id} failed: {text[:500]}")
            url = _first_media_url(text)
            terminal = (
                "completed" in low
                or "all_terminal: true" in low
                or '"status": "completed"' in low
                or "status:completed" in low.replace(" ", "")
            )
            if "in_progress" in low and not terminal:
                time.sleep(2.0)
                continue
            if url and terminal:
                return {"job_id": job_id, "result_url": url, "raw_text": text}
            if url and "failed" not in low:
                # Some payloads only return the URL once done
                return {"job_id": job_id, "result_url": url, "raw_text": text}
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
        args = {
            "params": {
                "model": payload.get("model") or "soul_cinematic",
                "prompt": payload.get("prompt") or "",
                "aspect_ratio": payload.get("aspect_ratio") or "16:9",
                "count": 1,
            },
            "context": "Loop pipeline scene still via MCP HTTP",
        }
        # Higher tiers cost more credits — only set when explicitly requested.
        # Default choice-step uses 720p without quality bump (cheaper base).
        quality = payload.get("quality")
        resolution = payload.get("resolution")
        if quality and str(quality) in {"1.5k", "2k"}:
            args["params"]["quality"] = str(quality)
        elif resolution and str(resolution) in {"1.5k", "2k"}:
            args["params"]["quality"] = str(resolution)
        elif resolution and str(resolution) in {"480p", "540p", "720p"}:
            args["params"]["resolution"] = str(resolution)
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

    if kind in ("loop", "seedance", "thumbnail"):
        if kind == "thumbnail":
            # Thumbnail still via image model
            args = {
                "params": {
                    "model": payload.get("model") or "soul_cinematic",
                    "prompt": payload.get("prompt") or "",
                    "aspect_ratio": payload.get("aspect_ratio") or "16:9",
                    "count": 1,
                },
                "context": "Loop pipeline thumbnail via MCP HTTP",
            }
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
                "duration": int(payload.get("duration") or 5),
                "draft": bool(payload.get("draft", True)),
                "generate_audio": bool(payload.get("generate_audio", True)),
            },
            "context": "Loop pipeline Seedance draft via MCP HTTP",
        }
        if medias:
            args["params"]["medias"] = medias
        submitted = client.call_tool("generate_video", args, timeout=180.0)
        text = _tool_result_text(submitted)
        job_id = _first_uuid(text)
        if not job_id:
            raise McpUnavailable(f"generate_video ohne job_id: {text[:400]}")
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
    deadline = time.time() + wait_s
    while time.time() < deadline:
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


# Choice-step stills: 720p = 1 MCP credit / cheaper HTTP than 1080p (see docs/cost-mcp-vs-api.md).
SCENE_OPTION_RESOLUTION = "720p"

# Distinct framing/light cues + seeds so three real options are not identical.
# prompt_lead is prepended (models weight the start); seed diversifies sampling.
SCENE_OPTION_VARIANTS: tuple[tuple[str, str, int], ...] = (
    (
        "Warm Amber",
        "VARIATION A (verbindlich, visuell anders): wärmeres bernsteinfarbenes Kaminlicht, "
        "engerer Ausschnitt auf den Herd, weniger Fensterfläche, mehr sichtbare Flammenbewegung "
        "als Anker. ",
        10421,
    ),
    (
        "Cooler Night",
        "VARIATION B (verbindlich, visuell anders): kühleres blaues Regenlicht außen, "
        "weiterer Raumblick, Kamin kleiner im Bild, Regen am Glas klar lesbar. ",
        20422,
    ),
    (
        "Closer Fire",
        "VARIATION C (verbindlich, visuell anders): Nahaufnahme des Feuers als alleiniger "
        "Anker, Fensterregen nur weich im Hintergrund, Glut und Funken im Vordergrund. ",
        30423,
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
) -> Path:
    """Generate or reuse a scene still — MCP first, then HTTP.

    Default out is raw/scene_still.png. Choice-step options pass distinct
    out_path, prompt_prefix, seed, inbox_key and 720p resolution.
    force=True skips reclaiming a prior inbox result (avoids identical copies).
    """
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
    http_model = resolve_image_model(theme)
    slot = (inbox_key or "scene").strip() or "scene"
    mcp_payload: dict[str, Any] = {
        "model": "soul_cinematic",
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "http_model": http_model,
        "resolution": res,
        "save_as": str(out),
        "inbox_key": slot,
    }
    http_payload: dict[str, Any] = {
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "resolution": res,
        "batch_size": 1,
        "enhance_prompt": True,
    }
    if seed is not None:
        mcp_payload["seed"] = int(seed)
        http_payload["seed"] = int(seed)

    def via_mcp() -> Path:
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
                model="soul_cinematic",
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
            model="soul_cinematic",
            settings=mcp_payload,
            inputs={},
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out

    def via_http() -> Path:
        submitted = submit(http_model, http_payload)
        request_id = str(submitted.get("request_id") or "")
        if not request_id:
            raise HiggsfieldError(f"Kein request_id: {submitted}")
        (run_dir / "meta" / "scene_request_id.txt").write_text(
            request_id + "\n", encoding="utf-8"
        )
        result = wait(request_id)
        url = _image_url_from_status(result)
        download_url(url, out)
        manifest.jobs.append(
            JobRecord(
                job_id=request_id,
                kind="scene",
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
            kind="scene",
            source="higgsfield_http",
            prompt=prompt,
            model=http_model,
            settings=http_payload,
            inputs={},
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out

    return _with_transport_fallback(
        kind="scene", mcp_fn=via_mcp, http_fn=via_http, prefer_http=prefer_http
    )


def generate_seedance_draft(
    manifest: RunManifest,
    theme: Theme,
    *,
    scene_path: Path | None = None,
    force: bool = False,
    prefer_http: bool = False,
) -> Path:
    """Generate Seedance draft — MCP first, then HTTP (draft:true → 480p)."""
    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "loop.mp4"
    if out.exists() and not force:
        return out

    scene = scene_path or (run_dir / "raw" / "scene_still.png")
    if not scene.exists():
        raise HiggsfieldError(f"Szene fehlt: {scene}")

    from .prompt_builder import prompts_for_generation

    prompt = prompts_for_generation(run_dir, theme)["seedance"]
    duration = int(theme.video_duration_seconds or 5)
    http_model = resolve_video_model(theme)
    mcp_payload = {
        "model": "seedance_2_5",
        "mode": "omni_reference",
        "prompt": prompt,
        "duration": duration,
        "draft": True,
        "generate_audio": True,
        "scene_path": str(scene),
        "save_as": str(out),
    }

    def via_mcp() -> Path:
        result = _invoke_mcp("loop", mcp_payload, run_dir, out)
        request_id = str(result.get("request_id") or result.get("job_id") or "mcp-loop")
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
            inputs={"scene": str(scene)},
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
            inputs={"image_url": public_url, "scene": str(scene)},
            request_id=request_id,
        )
        write_provenance_sidecar(manifest)
        return out

    return _with_transport_fallback(
        kind="loop", mcp_fn=via_mcp, http_fn=via_http, prefer_http=prefer_http
    )


def finalize_seedance_draft(
    manifest: RunManifest,
    *,
    draft_request_id: str | None = None,
    out_name: str = "loop_1080p.mp4",
) -> Path:
    """Finalize a completed Seedance draft to 1080p via official API."""
    run_dir = Path(manifest.run_dir)
    if not draft_request_id:
        id_path = run_dir / "meta" / "seedance_draft_request_id.txt"
        if not id_path.exists():
            raise HiggsfieldError("Keine seedance_draft_request_id.txt")
        draft_request_id = id_path.read_text(encoding="utf-8").strip()

    submitted = submit(
        FINALIZE_MODEL,
        {"draft_id": draft_request_id, "resolution": "1080p"},
    )
    request_id = str(submitted.get("request_id") or "")
    if not request_id:
        raise HiggsfieldError(f"Kein finalize request_id: {submitted}")
    (run_dir / "meta" / "seedance_finalize_request_id.txt").write_text(
        request_id + "\n", encoding="utf-8"
    )
    result = wait(request_id, timeout_seconds=900.0)
    url = _video_url_from_status(result)
    out = run_dir / "raw" / out_name
    download_url(url, out)
    # Prefer finalized loop as main loop when replacing
    loop_main = run_dir / "raw" / "loop.mp4"
    # Keep draft as loop_draft.mp4 if we overwrite loop.mp4
    if loop_main.exists() and out.resolve() != loop_main.resolve():
        draft_copy = run_dir / "raw" / "loop_draft_480p.mp4"
        if not draft_copy.exists():
            draft_copy.write_bytes(loop_main.read_bytes())
        out.replace(loop_main)
        out = loop_main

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
        settings={"draft_id": draft_request_id, "resolution": "1080p"},
        inputs={"draft_request_id": draft_request_id},
        request_id=request_id,
    )
    write_provenance_sidecar(manifest)
    return out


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
        if not http_allowed():
            raise HiggsfieldError(
                "Finalize (1080p) braucht aktuell Open API — "
                "setze HIGGSFIELD_ALLOW_HTTP=1 oder nutze local_ffmpeg_1080p."
            )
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
