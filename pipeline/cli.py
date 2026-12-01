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
from .assemble import (
    asset_gaps,
    build_full,
    build_preview,
    discover_assets,
    write_generation_plan,
)
from .ffmpeg_ops import require_ffmpeg
from .manifest import (
    find_latest_run,
    load_manifest,
    load_theme,
    new_run_dir,
    save_manifest,
)
from .models import JobRecord, RunManifest, Stage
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


@app.command("start")
def start(
    topic: str = typer.Option(
        "Regen & Kamin",
        "--topic",
        "-t",
        help="Freies Thema für Szene, Titel und Recherche.",
    ),
    minutes: int = typer.Option(
        60,
        "--minutes",
        "-m",
        help="Ziel-Videolänge in Minuten (Full-Render nach Freigabe).",
    ),
    theme: Optional[str] = typer.Option(
        None,
        "--theme",
        help="Theme-ID aus themes/ (Default: Auto aus Topic).",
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
        manifest.notes.append("research skipped")

    plan_path = write_generation_plan(run_dir, theme_obj, minutes)
    console.print(Panel(f"Asset-Plan → {plan_path}", title="2/4 Assets"))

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
                "Rohdateien fehlen noch. Nächster Schritt für den Agenten:\n"
                "1) Higgsfield MCP: Image → Video (omni_reference/start_image) → SFX\n"
                "2) Dateien nach raw/ speichern (siehe generation_plan.json)\n"
                "3) Dann: [bold]sleep-video preview --run "
                f"{run_dir}[/bold]\n\n"
                "Credits werden nur bei neuer Generierung verbraucht.\n"
                "Vorhandene raw/-Dateien nie neu erzeugen.",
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
        help="Bestätigt die Freigabe der Vorschau.",
    ),
) -> None:
    """Fortsetzungsbefehl: langes 1080p aus denselben Rohdateien."""
    _check_tools()
    if not yes:
        console.print(
            "[yellow]Full-Render nur nach Vorschau-Freigabe. "
            "Nochmal mit --yes ausführen.[/yellow]"
        )
        raise typer.Exit(1)
    run_dir = run or find_latest_run()
    if not run_dir:
        console.print("[red]Kein Run gefunden.[/red]")
        raise typer.Exit(2)
    manifest = load_manifest(run_dir)
    if not manifest.preview_path:
        console.print(
            "[red]Keine Vorschau im Manifest. Zuerst sleep-video preview.[/red]"
        )
        raise typer.Exit(2)
    theme_obj = load_theme(theme_id=manifest.theme_id, topic=manifest.topic)
    console.print(
        Panel(
            f"Full 1080p aus denselben Dateien ({minutes or manifest.duration_minutes} min)",
            title="4/4 Full",
        )
    )
    result = build_full(manifest, theme_obj, minutes=minutes)
    console.print(f"[green]✓[/green] Full: {result['full']}")
    console.print(f"Ausgabeordner: {Path(run_dir) / 'out'}")
    console.print("[dim]Nichts wurde veröffentlicht.[/dim]")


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
    table.add_row("topic", manifest.topic)
    table.add_row("stage", manifest.stage.value)
    table.add_row("minutes", str(manifest.duration_minutes))
    table.add_row("preview", manifest.preview_path or "—")
    table.add_row("full", manifest.full_path or "—")
    table.add_row("qc.passed", str(manifest.qc.get("passed")) if manifest.qc else "—")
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
    topic: str = typer.Option("Regen & Kamin", "--topic", "-t"),
    minutes: int = typer.Option(60, "--minutes", "-m"),
    theme: str = typer.Option("regen-kamin", "--theme"),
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
    console.print(
        Panel(
            f"Vorschau: [bold]{result['preview']}[/bold]\n"
            f"Thumbnail: {result.get('thumbnail')}\n"
            f"QC passed: {qc.get('passed')} "
            f"(freeze={qc.get('freeze_events')}, silence={qc.get('silence_events')})\n"
            f"Dauer: {qc.get('duration_seconds'):.1f}s\n\n"
            f"Ausgabe: {run_dir / 'out'}\n"
            "Bei Freigabe: [bold]sleep-video continue --yes[/bold]",
            title="Vorschau bereit — nicht veröffentlicht",
            style=style,
        )
    )


if __name__ == "__main__":
    app()
