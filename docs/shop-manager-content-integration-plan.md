# Shop-Manager Content-Integration — Plan

Stand: 2026-12-02 (Europe/Berlin).  
Dauerhafte Planungsnotiz (Workspace-Regel: `.cursor/rules/shop-manager-content-integration.mdc`).  
Verwandt: `docs/architecture-shared-core.md` (geteilter Kern + Adapter).

---

## 1) VISION

**Loop** und **Projekt Zero** werden langfristig **nicht** als eigene Repos weitergeführt.

Sie werden als **Module in `DachPRO/manager`** (Kawai Labs Shopverwaltung) aufgenommen — analog zu den bestehenden Modul-/Satelliten-Integrationen **Tracker** und **Voice-Agent** um Manager herum (Kopf ↔ Modul mit Config/Secrets/Status).

Zielbild:

- Ein Host (Manager): Multi-Shop-Verwaltung, Auth, Teams, Einladungen.
- Content-Pipelines (Sleep-/Ambient-Video aus Loop-Ideen; Social/Cards aus Zero-Ideen) als **Manager-Module**, nicht als Parallel-Apps.
- Shared Content Core: Assets/Metadaten einmal → Publish-Adapter → YouTube / Instagram / Spotify / Shopify-Media.

Kurzfristig: Loop bleibt lauffähig und nutzbar; Migration ist geplant und inkrementell, kein Big-Bang.

---

## 2) WARUM

Manager ist bereits **Multi-Tenant**:

- Benutzer, Shops/Entities, Teams, Einladungen, Rechte pro Modul.
- Einheitliches Auth (NextAuth), Deploy (Coolify), Einstellungen, Integrationen, Debug-Oberflächen.

Module **erben** Mandantenlogik, Auth, Deployment und Debug — statt in Loop/Zero erneut zu bauen.  
Shopify bleibt Commerce-SoT hinter Adaptern; Content-Publish ist eine **zusätzliche** Capability-Schicht, kein Ersatz für Katalog/Orders.

---

## 3) BAUSTEINE

| Baustein | Bedeutung | Anbindungspunkte (Manager) |
|----------|-----------|----------------------------|
| **Medien-Assets** | `CanonicalMediaAsset` / `CanonicalPublishPackage` | Erweiterung `lib/integration-types.ts`, Mapper in `lib/integration-mappers.ts` |
| **Publish-Interface** | `publish(package)` — getrennt von Commerce-Capabilities | Neu z. B. `lib/publish/*` (youtube, instagram, spotify, shopify-media) |
| **Job-Runner** | Ein Status + eine Debug-Stelle; **vor** bestehenden Cron-Jobs | Bestehende Cron-Auth/`Cron & Aufträge` nutzen, keinen parallelen Cron erfinden |
| **Channels** | Social/Publish-Capabilities | `lib/channels/providers.ts`, `docs/CHANNELS_MODULE.md` |
| **Asset-Quelle** | Produktmedien / Funnel | `lib/product-funnel/*`, Produktpflege |

Shared-Core-Pfeiler bleiben: gemeinsames Modell → Adapter → ein Runner (`docs/architecture-shared-core.md`).

---

## 4) PROZESSFLUSS

In **Shop-Überwachung → Prozessfluss** (`?tab=shopueberwachung&subtab=fluss`) einen **neuen Schritt** einplanen:

**nach Produktauswahl, vor Freigabe:** generieren → prüfen → veröffentlichen.

Bestehende Flüsse (Bestellüberwachung, Inventur & Lager) bleiben; Content-Pipeline ist ein weiterer `process=`-Zweig bzw. erweiterte Node-Kette — aus echten Läufen, keine Demo-Daten.

**Offen:** synchron im Request vs. Hintergrundjob (Job-Runner) — Entscheidung vor Implementierung, siehe §8.

Referenz-IST: `app/entitaeten/[slug]/shop-ueberwachung/*`, `lib/shop-ueberwachung/build-process-flow.ts`.

---

## 5) ANWENDUNGEN

- **Produktvideos / Produktbilder** aus vorhandenen Produktdaten (Shopify/CanonicalProduct + Funnel-Medien).
- **Shop-Werbung** (Creatives) und gezielte **Veröffentlichung** über Publish-Adapter.
- **Loop-Qualität** im Modul verbessern: Endergebnis, Zwischenergebnisse, Workflow-Erklärbarkeit (Prozessfluss + Job-Debug).

Zero liefert Ideen (Draft→Export, Credential-Trennung, Stages) — **kein** 1:1-Port der Next.js-App.

---

## 6) MESSUNG

Kein Mess-Tool von Grund auf bauen. Rückgrat:

- **Plattform-APIs:** Meta, Google, TikTok, Pinterest, Spotify for Artists, Amazon Attribution, Klaviyo (wo Credentials/Integrationen im Manager liegen oder geplant sind).
- **Analytics:** GA4 und/oder eigenes Event-Tracking als Ergänzung.

Messung hängt am gleichen Mandanten-/Integrationsmodell wie andere Connectoren.

---

## 7) VORGEHENSREGEL (Pflicht)

**Nicht blind zusammenflicken.**

Vor jedem Integrations- oder Migrationsschritt **gegenprüfen**:

Ware · Einkauf · Katalog · Verkauf · Einstellungen · Produktpflege · Funnels · Integrationen · Channels

- Bestehende Contracts, Permissions und SoT (Shopify/Canonical) respektieren.
- **Projekt Zero nicht 1:1 übernehmen** — nur brauchbare Muster.
- Loop-Funktionen nur als Modul spezifizieren (`docs/architecture/module-standard-v1.md` im Manager), wenn der Vertrag ohne Shopify-Leak und mit Entity-Scope steht.
- Keine parallelen Auth-/Secrets-/Cron-Stacks.

---

## 8) OFFEN

| Thema | Frage |
|-------|--------|
| **Prozessfluss-Technik** | Neuer Process-Kind vs. Erweiterung Order-Triage-Graph; UI-Nodes; Deep-Links in Produktpflege |
| **Mess-Architektur** | Welche Plattform-APIs zuerst; Event-Schema; wo gespeichert (Entity vs. extern) |
| **Migrationsreihenfolge** | Was zuerst: Canonical Media + Publish-Interface, Job-Runner, Loop-Modul-MVP, Zero-Ideen, Prozessfluss-Schritt, Messung |
| **Sync vs. Job** | Content-Generate/Publish im UI-Request oder nur über Job-Runner |
| **Repo-Sunset** | Wann Loop-/Zero-Repos read-only / archiviert werden |

---

## Unabhängige Prüfung (2026-12-02)

Ergebnisoffener Vergleich A/B/C durch [Zero vs Loop vs Manager](bc-e292c5de-fb62-5a81-bb2c-c66743a3f4a2):

| Option | Urteil |
|--------|--------|
| A Zero→Loop | Abgelehnt — Stack-Mismatch, Plan verbietet Merge, kein Mandant |
| B Loop→Zero | Abgelehnt — Zero ungeeignet als Host (Auth/Tenant/Jobs) |
| **C Module in Manager** | **Bestätigt** — mit Präzisierung: kein Blind-Merge; Loop kurz nutzbar; Zero nur Muster; lange Jobs als Satellite-Worker |

Offene Prüfpunkte der Analyse: Zero `npm ci`/Build mit User-PAT; Loop Doctor+YT-Smoke; Manager Upload-Scope-Gap vs Metrics-OAuth; Media-Blob-Store; Job-Timeouts.

---

## Kurz: Beziehung der Docs

| Doc | Rolle |
|-----|--------|
| Dieses Doc | **Plan:** Manager als Host; Loop/Zero → Module |
| `architecture-shared-core.md` | Technisches Ziel: Modell + Adapter + Runner |
| Manager `shop-platform.md` / `INTEGRATION_LAYER.md` | Bestehende Adapter-/Capability-Kanons im Host |
