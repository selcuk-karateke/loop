"""Per-file provenance and approval binding for Loop runs."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import AssetProvenance, ApprovalBinding, RunManifest


def file_sha256(path: Path, *, chunk: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def rel_to_run(run_dir: Path, path: Path) -> str:
    try:
        return str(path.resolve().relative_to(run_dir.resolve()))
    except ValueError:
        return str(path)


def record_asset(
    manifest: RunManifest,
    *,
    path: Path,
    kind: str,
    source: str,
    prompt: str | None = None,
    model: str | None = None,
    settings: dict[str, Any] | None = None,
    inputs: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> AssetProvenance:
    """Register or replace provenance for one file under the run."""
    run_dir = Path(manifest.run_dir)
    if not path.exists():
        raise FileNotFoundError(path)
    rel = rel_to_run(run_dir, path)
    entry = AssetProvenance(
        path=rel,
        sha256=file_sha256(path),
        kind=kind,
        prompt=prompt,
        model=model,
        settings=settings or {},
        inputs=inputs or {},
        request_id=request_id,
        source=source,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    # Replace same path
    others = [a for a in manifest.provenance if a.path != rel]
    others.append(entry)
    manifest.provenance = others
    manifest.assets[kind] = str(path)
    return entry


def get_provenance(manifest: RunManifest, rel_or_kind: str) -> AssetProvenance | None:
    for a in manifest.provenance:
        if a.path == rel_or_kind or a.kind == rel_or_kind:
            return a
    return None


def verify_file_unchanged(manifest: RunManifest, rel: str) -> bool:
    run_dir = Path(manifest.run_dir)
    path = run_dir / rel
    entry = get_provenance(manifest, rel)
    if not entry or not path.is_file():
        return False
    return file_sha256(path) == entry.sha256


def snapshot_paths(run_dir: Path, paths: dict[str, Path | None]) -> dict[str, str]:
    """Map logical name → sha256 for existing files."""
    out: dict[str, str] = {}
    for name, path in paths.items():
        if path and path.is_file():
            out[name] = file_sha256(path)
    return out


def bind_approval(
    manifest: RunManifest,
    *,
    stage: str,
    paths: dict[str, Path | None],
    extra: dict[str, Any] | None = None,
) -> ApprovalBinding:
    run_dir = Path(manifest.run_dir)
    binding = ApprovalBinding(
        stage=stage,
        file_hashes=snapshot_paths(run_dir, paths),
        music_gain_db=(
            float((manifest.research or {}).get("wizard", {}).get("music_gain_db"))
            if (manifest.research or {}).get("wizard", {}).get("music_gain_db") is not None
            else None
        ),
        clip_gain_db=(
            float((manifest.research or {}).get("wizard", {}).get("clip_gain_db"))
            if (manifest.research or {}).get("wizard", {}).get("clip_gain_db") is not None
            else None
        ),
        extra=extra or {},
        approved_at=datetime.now(timezone.utc).isoformat(),
    )
    bindings = [b for b in manifest.approvals if b.stage != stage]
    bindings.append(binding)
    manifest.approvals = bindings
    return binding


def get_binding(manifest: RunManifest, stage: str) -> ApprovalBinding | None:
    for b in manifest.approvals:
        if b.stage == stage:
            return b
    return None


def clear_bindings_from(manifest: RunManifest, stages: list[str]) -> None:
    drop = set(stages)
    manifest.approvals = [b for b in manifest.approvals if b.stage not in drop]


def binding_still_valid(
    manifest: RunManifest,
    stage: str,
    *,
    paths: dict[str, Path | None],
    music_gain_db: float | None = None,
    clip_gain_db: float | None = None,
) -> tuple[bool, list[str]]:
    """Return (ok, reasons) whether the stored approval still matches disk + mix."""
    binding = get_binding(manifest, stage)
    if not binding:
        return False, [f"Keine Freigabe für Stufe '{stage}'"]
    reasons: list[str] = []
    current = snapshot_paths(Path(manifest.run_dir), paths)
    for name, expected in binding.file_hashes.items():
        got = current.get(name)
        if got is None:
            reasons.append(f"Datei fehlt: {name}")
        elif got != expected:
            reasons.append(f"Datei geändert seit Freigabe: {name}")
    for name in current:
        if name not in binding.file_hashes:
            reasons.append(f"Neue Datei seit Freigabe: {name}")
    if music_gain_db is not None and binding.music_gain_db is not None:
        if abs(float(music_gain_db) - float(binding.music_gain_db)) > 1e-6:
            reasons.append("music_gain_db weicht von Freigabe ab")
    if clip_gain_db is not None and binding.clip_gain_db is not None:
        if abs(float(clip_gain_db) - float(binding.clip_gain_db)) > 1e-6:
            reasons.append("clip_gain_db weicht von Freigabe ab")
    return (len(reasons) == 0, reasons)


def write_provenance_sidecar(manifest: RunManifest) -> Path:
    path = Path(manifest.run_dir) / "meta" / "provenance.json"
    path.write_text(
        json.dumps(
            [a.model_dump() for a in manifest.provenance],
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return path
