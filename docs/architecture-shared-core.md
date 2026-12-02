# Architektur-Vision: Shared Content Core

Stand: 2026-12-02 (Europe/Berlin). Dauerhafte Workspace-Regel (auch `.cursor/rules/shared-content-core.mdc`, `AGENTS.md`).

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

## Drei Pfeiler

1. **Gemeinsames Datenmodell** — Assets (Video, Audio, Bilder) und Metadaten (Titel, Beschreibung, Tags, Thumbnails, Rechte) einmal; Plattformen lesen daraus.
2. **Upload-Abstraktion** — Kern kennt nur Interfaces; konkrete API-Aufrufe (`videos.insert`, Instagram Graph, …) leben ausschließlich in Adaptern.
3. **Ein Job-Runner** — alle Pipelines über denselben Runner; ein Job-Status und eine Debug-Stelle.

## Was das nicht heißt

- **Projekt Zero** (`selcuk-karateke/project-zero`) **nicht** in Loop hineinzwingen oder als Host missbrauchen.
- Zero bleibt eigenes Social/Spotify/Instagram-Produkt; Loop bleibt Sleep-Loop-Produktion.
- Erlaubt: Ideen klauen (Draft→Export-Packaging, Credential-Trennung, wiederholbare Stages).
- Verboten: Zero-Code blind mergen, Loop-Runtime durch Next.js/Prisma ersetzen nur wegen Konvergenz.

## Umsetzungshinweis

Heute: Loop hat YouTube-OAuth im `pipeline/`-Pfad; Zero hat Instagram/Spotify in Next.js. Konvergenz ist **inkrementell** (Modell → Interfaces → Runner), ohne die laufende Loop-App zu brechen.
