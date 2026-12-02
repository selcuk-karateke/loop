"""Official Open Higgsfield HTTP client (submit / poll / download / finalize).

Auth: Authorization: Key <KEY_ID:KEY_SECRET>
Env: HIGGSFIELD_API_KEY or HF_KEY (full credential), optional HF_API_KEY+HF_API_SECRET.
"""

from __future__ import annotations

import mimetypes
import os
import time
from pathlib import Path
from typing import Any

import httpx

from .access import load_project_env
from .models import JobRecord, RunManifest, Theme
from .provenance import record_asset, write_provenance_sidecar

BASE_URL = "https://api.higgsfield.ai"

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


def configured() -> bool:
    return bool(api_key())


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


def generate_scene_still(
    manifest: RunManifest,
    theme: Theme,
    *,
    force: bool = False,
) -> Path:
    """Generate or reuse raw/scene_still.png via Soul HTTP API."""
    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "scene_still.png"
    if out.exists() and not force:
        return out

    model = resolve_image_model(theme)
    prompt = theme.scene_prompt.strip()
    payload = {
        "prompt": prompt,
        "aspect_ratio": "16:9",
        "resolution": "1080p",
        "batch_size": 1,
        "enhance_prompt": True,
    }
    submitted = submit(model, payload)
    request_id = str(submitted.get("request_id") or "")
    if not request_id:
        raise HiggsfieldError(f"Kein request_id: {submitted}")
    (run_dir / "meta" / "scene_request_id.txt").write_text(request_id + "\n", encoding="utf-8")

    result = wait(request_id)
    url = _image_url_from_status(result)
    # Prefer png; URL may be jpeg — keep .png name for pipeline convention
    download_url(url, out)
    # If server returned jpeg bytes with png name, still ok for ffmpeg

    manifest.jobs.append(
        JobRecord(
            job_id=request_id,
            kind="scene",
            model=model,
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
        model=model,
        settings=payload,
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
) -> Path:
    """Generate Seedance draft (draft:true → 480p) → raw/loop.mp4."""
    run_dir = Path(manifest.run_dir)
    out = run_dir / "raw" / "loop.mp4"
    if out.exists() and not force:
        return out

    scene = scene_path or (run_dir / "raw" / "scene_still.png")
    if not scene.exists():
        raise HiggsfieldError(f"Szene fehlt: {scene}")

    public_url = upload_file(scene)
    model = resolve_video_model(theme)
    prompt = theme.video_prompt.strip()
    duration = int(theme.video_duration_seconds or 5)
    payload: dict[str, Any] = {
        "prompt": prompt,
        "image_url": public_url,
        "end_image_url": public_url,
        "duration": duration,
        "draft": True,
        "generate_audio": True,
        "output_format": "mp4",
    }
    submitted = submit(model, payload)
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
            model=model,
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
        model=model,
        settings=payload,
        inputs={"image_url": public_url, "scene": str(scene)},
        request_id=request_id,
    )
    write_provenance_sidecar(manifest)
    return out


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
) -> dict[str, Any]:
    """
    Unattended path: scene → Seedance draft → optional finalize.
    Reuses existing raw files unless force_* is set.
    """
    if not configured():
        raise HiggsfieldError("Higgsfield API Key fehlt")

    scene = generate_scene_still(manifest, theme, force=force_scene)
    loop = generate_seedance_draft(
        manifest, theme, scene_path=scene, force=force_loop
    )
    finalized = None
    if finalize:
        finalized = finalize_seedance_draft(manifest)

    return {
        "scene": str(scene),
        "loop": str(loop),
        "finalized": str(finalized) if finalized else None,
        "jobs": [j.model_dump() for j in manifest.jobs[-3:]],
    }
