# Architektur-Vision: Shared Content Core

Stand: 2026-12-02 (Europe/Berlin). Dauerhafte Workspace-Regel (auch `.cursor/rules/shared-content-core.mdc`, `AGENTS.md`).

Planungsnotiz Host/Migration: `docs/shop-manager-content-integration-plan.md`.

## Ziel

Content einmal anlegen, gezielt auf **YouTube**, **Instagram** und **Spotify** verteilen.

```
  [ Assets + Metadaten ]  ← gemeinsames Datenmodell
            │
            ▼
      [ Job-Runner ]      ← eine Pipeline-Engine, ein Status/Debug
            │
   ┌────────┼────────┐
   ▼        ▼        ▼
 YouTube  Instagram  Spotify   ← dünne Adapter (Upload-Interface pro Plattform)
```

Langfristiger Host: **`DachPRO/manager`** (Module statt Parallel-Repos Loop/Zero).

## Drei Pfeiler

1. **Gemeinsames Datenmodell** — Assets (Video, Audio, Bilder) und Metadaten (Titel, Beschreibung, Tags, Thumbnails, Rechte) einmal; Plattformen lesen daraus.
2. **Upload-Abstraktion** — Kern kennt nur Interfaces; konkrete API-Aufrufe (`videos.insert`, Instagram Graph, …) leben ausschließlich in Adaptern.
3. **Ein Job-Runner** — alle Pipelines über denselben Runner; ein Job-Status und eine Debug-Stelle.

## Was das nicht heißt

- Zero-Code **nicht 1:1** übernehmen; Loop nicht blind in Manager mergen.
- Erlaubt: Ideen klauen (Draft→Export-Packaging, Credential-Trennung, wiederholbare Stages).
- Verboten: parallele Auth/Secrets/Cron-Stacks; bestehende Ware/Katalog/Channels ignorieren.

## Umsetzungshinweis

Heute: Loop hat YouTube-OAuth im `pipeline/`-Pfad; Zero hat Instagram/Spotify in Next.js; Manager hat Canonical Product/Order und Channels. Konvergenz ist **inkrementell** (Modell → Interfaces → Runner → Module), ohne die laufende Loop-App kurzfristig zu brechen.
