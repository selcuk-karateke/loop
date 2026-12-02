"""Higgsfield generation — MCP by default (Plan credits), HTTP only if opted in.

Transports:
  - mcp (default): Cursor MCP / inbox bridge → Plan-Credits (not Open API USD)
  - http (opt-in): Open API Key wallet — only with HIGGSFIELD_ALLOW_HTTP=1

See docs/cost-mcp-vs-api.md — MCP and HTTP are separate wallets.
App must NOT burn the Open API key unless the user explicitly allows it.
"""

from __future__ import annotations

import json
import mimetypes
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from .access import load_project_env
from .models import JobRecord, RunManifest, Theme
from .provenance import record_asset, write_provenance_sidecar

BASE_URL = "https://api.higgsfield.ai"
MCP_URL = "https://mcp.higgsfield.ai/mcp"
# How long to wait for an agent to drop meta/mcp_inbox/<kind>.result.json
_DEFAULT_MCP_WAIT = {"scene": 300.0, "loop": 900.0, "thumbnail": 300.0}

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


def mcp_available() -> bool:
    """MCP path is always usable via inbox bridge (agent drops results)."""
    return True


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


def _invoke_mcp(kind: str, payload: dict[str, Any], run_dir: Path, out: Path) -> dict[str, Any]:
    """
    MCP path: claim inbox result, call registered executor, or write request and wait.
    Never charges the Open API Key wallet.
    """
    claimed = _claim_mcp_inbox(run_dir, kind, out)
    if claimed:
        return claimed

    if _MCP_EXECUTOR is not None:
        result = _MCP_EXECUTOR(kind, payload)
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
                f"MCP-Executor lieferte keine Media für {kind}: {result}"
            )
        return result

    # No in-process executor: write request and poll inbox (agent fulfills via MCP tools)
    req_path = _write_mcp_request(run_dir, kind, payload)
    wait_s = mcp_wait_seconds(kind)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        claimed = _claim_mcp_inbox(run_dir, kind, out)
        if claimed:
            return claimed
        time.sleep(2.0)
    raise McpUnavailable(
        f"MCP-Auftrag wartet auf Cursor/Higgsfield-MCP "
        f"({req_path.name}, {wait_s:.0f}s Timeout). "
        f"Kein Open-API-Fallback — Plan-Credits statt API-USD. "
        f"MCP_URL={MCP_URL}"
    )


def generate_scene_still(
    manifest: RunManifest,
    theme: Theme,
    *,
    force: bool = False,
    prefer_http: bool = False,
) -> Path:
    """Generate or reuse raw/scene_still.png — MCP first, then HTTP."""
    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "scene_still.png"
    if out.exists() and not force:
        return out

    from .prompt_builder import prompts_for_generation

    prompt = prompts_for_generation(run_dir, theme)["scene"]
    http_model = resolve_image_model(theme)
    mcp_payload = {
        "model": "soul_cinematic",
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "http_model": http_model,
        "resolution": "1080p",
        "save_as": str(out),
    }
    http_payload = {
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "batch_size": 1,
        "enhance_prompt": True,
    }

    def via_mcp() -> Path:
        result = _invoke_mcp("scene", mcp_payload, run_dir, out)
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
