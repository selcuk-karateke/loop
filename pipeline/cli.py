from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .access import load_project_env

load_project_env()

from .assemble import (
    asset_gaps,
    build_final_loop,
    build_full,
    build_preview,
    discover_assets,
    write_generation_plan,
)
from .ffmpeg_ops import require_ffmpeg
from .higgsfield import configured as hf_configured
from .higgsfield import generate_assets as hf_generate_assets
from .manifest import (
    find_latest_run,
    load_manifest,
    load_theme,
    new_run_dir,
    save_manifest,
)
from .models import JobRecord, RunManifest, Stage
from .provenance import (
    binding_still_valid,
    draft_binding_paths,
    final_loop_binding_paths,
    write_provenance_sidecar,
)
from .research import research_topic

app = typer.Typer(
    name="sleep-video",
    help="Wiederholbare KI-Schlafvideo-Produktion (Higgsfield MCP + FFmpeg).",
    add_completion=False,
    no_args_is_help=True,
)
console = Console()


def _check_tools() -> None:
    require_ffmpeg()
    console.print("[green]✓[/green] FFmpeg verfügbar")


@app.command("doctor")
def doctor() -> None:
    """Prüft FFmpeg und zeigt Pipeline-Status."""
    _check_tools()
    console.print(f"Pipeline-Version: {__version__}")
    latest = find_latest_run()
    if latest:
        console.print(f"Letzter Run: {latest}")
    else:
        console.print("Noch keine Runs.")
    from . import db as loop_db

    pg = loop_db.status()
    if not pg.get("configured"):
        console.print("[yellow]Postgres:[/yellow] DATABASE_URL fehlt — nur Dateisystem")
    elif pg.get("ok"):
        console.print("[green]✓[/green] Postgres erreichbar (DATABASE_URL)")
    else:
        console.print(f"[red]Postgres:[/red] {pg.get('error')}")


@app.command("higgsfield-oauth-status")
def higgsfield_oauth_status_cmd() -> None:
    """Zeigt Higgsfield-MCP-OAuth-Status (Plan-Credits Bearer)."""
    from .higgsfield_mcp_oauth import oauth_status

    status = oauth_status()
    console.print(status)


@app.command("higgsfield-oauth-start")
def higgsfield_oauth_start_cmd(
    open_browser: bool = typer.Option(
        True, "--open/--no-open", help="Auth-URL im Browser öffnen"
    ),
) -> None:
    """Startet MCP-OAuth (PKCE). API muss für den Callback laufen (:8787)."""
    from .higgsfield_mcp_oauth import build_auth_url

    result = build_auth_url()
    if not result.get("ok"):
        console.print(f"[red]{result.get('error')}[/red]")
        if result.get("setup_help"):
            console.print(result["setup_help"])
        raise typer.Exit(1)
    url = result["auth_url"]
    console.print(Panel(url, title="Higgsfield MCP Auth-URL", border_style="cyan"))
    console.print(
        "Nach dem Login landet der Callback auf "
        f"{result.get('redirect_uri')} und speichert HIGGSFIELD_MCP_BEARER."
    )
    if open_browser:
        import webbrowser

        webbrowser.open(url)


@app.command("higgsfield-oauth-refresh")
def higgsfield_oauth_refresh_cmd() -> None:
    """Erneuert den MCP Access-Token via Refresh-Token."""
    from .higgsfield_mcp_oauth import refresh_access_token

    result = refresh_access_token()
    console.print(result)
    if not result.get("ok"):
        raise typer.Exit(1)


@app.command("db-migrate")
def db_migrate(
    limit: Optional[int] = typer.Option(
        None, "--limit", help="Max. Anzahl Runs aus runs/ spiegeln"
    ),
) -> None:
    """Schema anlegen und bestehende runs/*/meta nach Postgres spiegeln."""
    from . import db as loop_db

    if not loop_db.configured():
        console.print("[red]DATABASE_URL fehlt in .env[/red]")
        raise typer.Exit(1)
    if not loop_db.ensure_schema():
        console.print(f"[red]Schema fehlgeschlagen:[/red] {loop_db.last_error()}")
        raise typer.Exit(1)
    result = loop_db.migrate_filesystem_runs(limit=limit)
    console.print(result)
    if not result.get("ok"):
        raise typer.Exit(1)


@app.command("start")
def start(
    topic: str = typer.Option(
        ...,
        "--topic",
        "-t",
        help="Freies Thema für Szene, Titel und Recherche (kein YAML-Fallback).",
    ),
    minutes: int = typer.Option(
        60,
        "--minutes",
        "-m",
        help="Ziel-Videolänge in Minuten (Full-Render nach Freigabe). Default 60.",
    ),
    theme: Optional[str] = typer.Option(
        None,
        "--theme",
        help="Optionaler theme_id-Slug (YAML wird nicht geladen).",
    ),
    skip_research: bool = typer.Option(
        False,
        "--skip-research",
        help="YouTube-Recherche überspringen.",
    ),
    reuse_assets_from: Optional[Path] = typer.Option(
        None,
        "--reuse-assets-from",
        help="Rohdateien aus anderem Run kopieren (spart Credits).",
    ),
    assemble_only: bool = typer.Option(
        False,
        "--assemble-only",
        help="Nur assemblieren wenn raw/ schon befüllt ist.",
    ),
) -> None:
    """
    Startbefehl: Recherche → Asset-Plan → (falls raw vorhanden) Vorschau.

    Higgsfield-Generierung läuft über den Cursor-Agenten / MCP.
    Rohdateien werden wiederverwendet, sobald sie in raw/ liegen.
    """
    _check_tools()
    theme_obj = load_theme(theme_id=theme, topic=topic)
    run_dir = new_run_dir(topic)
    manifest = RunManifest(
        run_id=run_dir.name,
        topic=topic,
        theme_id=theme_obj.id,
        duration_minutes=minutes,
        stage=Stage.research,
        run_dir=str(run_dir),
        title=theme_obj.title_de,
        description=theme_obj.description_de,
    )

    if not skip_research:
        console.print(Panel(f"Recherche: [bold]{topic}[/bold]", title="1/4 Research"))
        research = research_topic(topic, run_dir / "meta")
        manifest.research = research
        if research.get("ok"):
            console.print(
                f"[green]✓[/green] {len(research.get('items', []))} Titel gefunden "
                "(Views übersprungen)"
            )
        else:
            console.print(
                "[yellow]![/yellow] Recherche nicht verfügbar — Produktion läuft weiter."
            )
            for note in research.get("notes", []):
                console.print(f"  {note}")
    else:
        manifest.research = {
            "query": topic,
            "items": [],
            "ok": True,
            "skipped": True,
            "notes": ["research skipped"],
        }
        manifest.notes.append("research skipped")

    from .prompt_builder import build_and_write

    # Research runs first so Seedance/meta consume YouTube keywords.
    built = build_and_write(
        run_dir,
        topic=topic,
        look=None,
        theme=theme_obj,
        research=manifest.research,
    )
    theme_obj.scene_prompt = built["prompts"]["scene"]
    theme_obj.video_prompt = built["prompts"]["seedance"]
    theme_obj.thumbnail_prompt = built["prompts"]["thumbnail"]
    plan_path = write_generation_plan(run_dir, theme_obj, minutes)
    console.print(Panel(f"Asset-Plan → {plan_path}", title="2/4 Assets"))
    console.print(
        f"  Prompts → meta/scene_prompt.txt, seedance_prompt.txt, thumbnail_prompt.txt "
        f"({built.get('source')})"
    )

    if reuse_assets_from:
        src = Path(reuse_assets_from) / "raw"
        if not src.exists():
            raise typer.BadParameter(f"Keine raw/ unter {reuse_assets_from}")
        for item in src.iterdir():
            if item.is_file():
                shutil.copy2(item, run_dir / "raw" / item.name)
                console.print(f"  reused {item.name}")
        manifest.notes.append(f"reused assets from {reuse_assets_from}")

    assets = discover_assets(run_dir)
    gaps = asset_gaps(assets)
    save_manifest(manifest)

    if gaps and not assemble_only:
        console.print(
            Panel(
                "Rohdateien fehlen noch. Unbeaufsichtigt (HTTP-API):\n"
                f"  [bold]sleep-video generate --run {run_dir}[/bold]\n"
                "Oder Agent/MCP: Image → Seedance Draft → Dateien nach raw/\n"
                "Dann: [bold]sleep-video preview --run "
                f"{run_dir}[/bold]\n\n"
                "Credits nur bei neuer Generierung; vorhandene raw/ wiederverwenden.",
                title="Warte auf Higgsfield-Assets",
                style="yellow",
            )
        )
        for g in gaps:
            console.print(f"  • fehlt: {g}")
        console.print(f"\nRun-Ordner: [bold]{run_dir}[/bold]")
        raise typer.Exit(code=0)

    if gaps and assemble_only:
        console.print("[red]assemble-only, aber Assets fehlen:[/red]")
        for g in gaps:
            console.print(f"  • {g}")
        raise typer.Exit(code=2)

    console.print(Panel("Vorschau bauen + QC", title="3/4 Preview"))
    result = build_preview(manifest, theme_obj)
    _print_preview_result(result, run_dir)


@app.command("preview")
def preview(
    run: Optional[Path] = typer.Option(
        None,
        "--run",
        "-r",
        help="Run-Ordner. Default: letzter Run.",
    ),
) -> None:
    """Baut die kurze Vorschau aus vorhandenen Rohdateien (Loop-Übergang ≥2×)."""
    _check_tools()
    run_dir = run or find_latest_run()
    if not run_dir:
        console.print("[red]Kein Run gefunden. Zuerst: sleep-video start[/red]")
        raise typer.Exit(2)
    manifest = load_manifest(run_dir)
    theme_obj = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    result = build_preview(manifest, theme_obj)
    # Align CLI wizard status with App (shared manifest)
    research = dict(manifest.research or {})
    wizard = dict(research.get("wizard") or {})
    wizard.update(
        {
            "preview_approved": None,
            "draft_approved": None,
            "loop_final_approved": None,
            "step": 5,
            "draft_result": {
                "draft": result.get("draft"),
                "plays_twice": True,
            },
        }
    )
    research["wizard"] = wizard
    manifest = load_manifest(run_dir)
    manifest.research = research
    save_manifest(manifest)
    _print_preview_result(result, Path(run_dir))


@app.command("continue")
def continue_cmd(
    run: Optional[Path] = typer.Option(
        None,
        "--run",
        "-r",
        help="Run-Ordner mit freigegebener Vorschau.",
    ),
    minutes: Optional[int] = typer.Option(
        None,
        "--minutes",
        "-m",
        help="Override der Ziel-Länge in Minuten.",
    ),
    yes: bool = typer.Option(
        False,
        "--yes",
        "-y",
        help="Setzt nur den bereits freigegebenen Stand fort (keine neue Freigabe).",
    ),
) -> None:
    """Langvideo nur wenn Draft- und Final-Loop-Freigaben noch zum Stand passen."""
    _check_tools()
    if not yes:
        console.print(
            "[yellow]Full-Render nur nach Draft- und Final-Loop-Freigabe. "
            "Nochmal mit --yes ausführen.[/yellow]"
        )
        raise typer.Exit(1)
    run_dir = run or find_latest_run()
    if not run_dir:
        console.print("[red]Kein Run gefunden.[/red]")
        raise typer.Exit(2)
    run_dir = Path(run_dir)
    manifest = load_manifest(run_dir)
    if not manifest.preview_path:
        console.print(
            "[red]Keine Vorschau im Manifest. Zuerst sleep-video preview.[/red]"
        )
        raise typer.Exit(2)
    theme_obj = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    research = dict(manifest.research or {})
    wizard = dict(research.get("wizard") or {})

    if wizard.get("draft_approved") is not True or wizard.get("preview_approved") is not True:
        console.print(
            "[red]--yes setzt keine Freigabe. Draft/Vorschau zuerst in der App "
            "oder per API freigeben.[/red]"
        )
        raise typer.Exit(2)
    if wizard.get("loop_final_approved") is not True:
        console.print(
            "[red]Final-Loop (1080p) muss freigegeben sein, bevor Langvideo startet. "
            "--yes erfindet keine Freigabe.[/red]"
        )
        raise typer.Exit(2)

    ok_draft, reasons_draft = binding_still_valid(
        manifest,
        "draft",
        paths=draft_binding_paths(run_dir),
        music_gain_db=wizard.get("music_gain_db"),
        clip_gain_db=wizard.get("clip_gain_db"),
    )
    ok_final, reasons_final = binding_still_valid(
        manifest,
        "final_loop",
        paths=final_loop_binding_paths(run_dir),
        music_gain_db=wizard.get("music_gain_db"),
        clip_gain_db=wizard.get("clip_gain_db"),
    )
    if not ok_draft or not ok_final:
        console.print(
            "[red]Freigabe passt nicht mehr zum aktuellen Stand "
            "(Bild/Ton/Mix geändert). Neue Vorschau + Freigabe nötig.[/red]"
        )
        for r in reasons_draft + reasons_final:
            console.print(f"  • {r}")
        raise typer.Exit(2)

    console.print(
        Panel(
            f"Full 1080p aus freigegebenem Final-Loop "
            f"({minutes or manifest.duration_minutes} min, stream-copy unit)",
            title="Langvideo",
        )
    )
    result = build_full(manifest, theme_obj, minutes=minutes)
    manifest = load_manifest(run_dir)
    research = dict(manifest.research or {})
    wizard = dict(research.get("wizard") or {})
    wizard["step"] = 7
    research["wizard"] = wizard
    manifest.research = research
    save_manifest(manifest)
    console.print(f"[green]✓[/green] Full: {result['full']}")
    console.print(f"Ausgabeordner: {Path(run_dir) / 'out'}")
    console.print("[dim]Nichts wurde veröffentlicht.[/dim]")


@app.command("generate")
def generate_cmd(
    run: Optional[Path] = typer.Option(None, "--run", "-r"),
    force_scene: bool = typer.Option(False, "--force-scene"),
    force_loop: bool = typer.Option(False, "--force-loop"),
    finalize: bool = typer.Option(
        False,
        "--finalize",
        help="Nach Draft-Review Seedance auf 1080p finalisieren (Credits).",
    ),
) -> None:
    """Szene + Seedance-Draft — Default MCP (Plan-Credits), kein Open-API-USD."""
    if not hf_configured():
        console.print("[red]Higgsfield MCP-Pfad nicht nutzbar.[/red]")
        raise typer.Exit(2)
    run_dir = run or find_latest_run()
    if not run_dir:
        console.print("[red]Kein Run. Zuerst: sleep-video start[/red]")
        raise typer.Exit(2)
    manifest = load_manifest(run_dir)
    theme_obj = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    console.print(
        Panel(
            "Higgsfield MCP-first (Plan-Credits). "
            "HTTP nur mit HIGGSFIELD_ALLOW_HTTP=1. "
            "Inbox: meta/mcp_inbox/*.request.json",
            title="Generate",
        )
    )
    result = hf_generate_assets(
        manifest,
        theme_obj,
        force_scene=force_scene,
        force_loop=force_loop,
        finalize=finalize,
        prefer_http=False,
    )
    write_provenance_sidecar(manifest)
    save_manifest(manifest)
    console.print(json.dumps(result, indent=2))
    console.print(f"[green]✓[/green] Jobs: {len(manifest.jobs)}")


@app.command("status")
def status(
    run: Optional[Path] = typer.Option(None, "--run", "-r"),
) -> None:
    """Zeigt Manifest, Assets und QC eines Runs."""
    run_dir = run or find_latest_run()
    if not run_dir:
        console.print("Keine Runs.")
        raise typer.Exit(0)
    man_path = Path(run_dir) / "meta" / "manifest.json"
    if not man_path.exists():
        assets = discover_assets(Path(run_dir))
        console.print(f"Run ohne Manifest: {run_dir}")
        for k, v in assets.items():
            console.print(f"  {k}: {v.name}")
        raise typer.Exit(0)
    manifest = load_manifest(run_dir)
    table = Table(title=f"Run {manifest.run_id}")
    table.add_column("Feld")
    table.add_column("Wert")
    wizard = (manifest.research or {}).get("wizard") or {}
    table.add_row("topic", manifest.topic)
    table.add_row("stage", manifest.stage.value)
    table.add_row("minutes", str(manifest.duration_minutes))
    table.add_row("preview", manifest.preview_path or "—")
    table.add_row("full", manifest.full_path or "—")
    table.add_row("qc.passed", str(manifest.qc.get("passed")) if manifest.qc else "—")
    table.add_row("audio_approved", str(wizard.get("audio_approved")))
    table.add_row("draft_approved", str(wizard.get("draft_approved")))
    table.add_row("loop_final_approved", str(wizard.get("loop_final_approved")))
    table.add_row("audio_source", str(wizard.get("audio_source")))
    table.add_row("finalize_mode", str(wizard.get("finalize_mode")))
    table.add_row("is_sample_run", str(wizard.get("is_sample_run")))
    console.print(table)
    assets = discover_assets(Path(run_dir))
    console.print("Assets:")
    for k, v in assets.items():
        console.print(f"  {k}: {v}")
    gaps = asset_gaps(assets)
    if gaps:
        console.print("[yellow]Lücken:[/yellow]")
        for g in gaps:
            console.print(f"  • {g}")


@app.command("init-from-raw")
def init_from_raw(
    run: Path = typer.Argument(..., help="Vorhandener Run-Ordner mit raw/"),
    topic: str = typer.Option(..., "--topic", "-t", help="Freies Thema (kein YAML-Fallback)"),
    minutes: int = typer.Option(60, "--minutes", "-m"),
    theme: str | None = typer.Option(None, "--theme", help="Optionaler theme_id-Slug"),
) -> None:
    """Erzeugt Manifest für einen manuell befüllten Run (z. B. Agent-Testdurchlauf)."""
    theme_obj = load_theme(theme_id=theme, topic=topic)
    run = run.resolve()
    for sub in ("raw", "preview", "full", "meta", "out"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    manifest = RunManifest(
        run_id=run.name,
        topic=topic,
        theme_id=theme_obj.id,
        duration_minutes=minutes,
        stage=Stage.assets,
        run_dir=str(run),
        title=theme_obj.title_de,
        description=theme_obj.description_de,
    )
    write_generation_plan(run, theme_obj, minutes)
    assets = discover_assets(run)
    for k, v in assets.items():
        manifest.jobs.append(
            JobRecord(
                job_id=f"local-{k}",
                kind=k,
                status="ready",
                local_path=str(v),
            )
        )
    manifest.assets = {k: str(v) for k, v in assets.items()}
    save_manifest(manifest)
    console.print(f"[green]✓[/green] Manifest → {run / 'meta' / 'manifest.json'}")
    console.print(json.dumps(manifest.assets, indent=2))


def _print_preview_result(result: dict, run_dir: Path) -> None:
    qc = result.get("qc") or {}
    style = "green" if qc.get("passed") else "yellow"
    seam = result.get("seam_check") or (run_dir / "preview" / "draft_seam_check.mp4")
    music_seam = result.get("music_seam_check") or (
        run_dir / "preview" / "music_seam_check.wav"
    )
    console.print(
        Panel(
            f"Draft: [bold]{result.get('draft') or result.get('preview')}[/bold]\n"
            f"Seam-Check (≥2× abspielen): {seam}\n"
            f"Musik-Übergang: {music_seam}\n"
            f"Thumbnail: {result.get('thumbnail')}\n"
            f"QC passed: {qc.get('passed')} "
            f"(freeze={qc.get('freeze_events')}, silence={qc.get('silence_events')})\n"
            f"Dauer: {qc.get('duration_seconds'):.1f}s\n\n"
            f"Ausgabe: {run_dir / 'out'}\n"
            "Bei Freigabe: [bold]sleep-video continue --yes[/bold] "
            "(Final-Loop 1080p, dann Langvideo)",
            title="Vorschau bereit — nicht veröffentlicht",
            style=style,
        )
    )


if __name__ == "__main__":
    app()
