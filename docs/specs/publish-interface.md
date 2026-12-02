# Spec: Publish-Interface `publish(package)`

Stand: 2026-12-02 (Europe/Berlin) · Status: **draft** · Keine Implementierung in diesem Doc  
Abhängig: `docs/specs/canonical-media-assets.md`  
Plan: `docs/shop-manager-content-integration-plan.md`  
Pilot-Adapter: **YouTube** (`videos.insert` + optional `thumbnails.set`). Instagram/Spotify/Shopify-Media: Stub-Verträge, gleiche Fehlercodes wo sinnvoll.

---

## 1. Ziel

Kern und Job-Runner rufen **keine** Plattform-APIs direkt auf. Jede Zielplattform implementiert `PublishAdapter`. Commerce-Capabilities (`products.write` usw.) bleiben getrennt.

```
CanonicalPublishPackage
        │
        ▼
  PublishPort.publish(package) / validate / …
        │
   ┌────┴────┐
   ▼         ▼
YouTube   (IG / Spotify / …)
 Adapter
```

---

## 2. Gemeinsame Typen (Rückgabe)

### 2.1 `PublishResult`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `ok` | `boolean` | ja | Gesamt-Erfolg (Video/Hauptmedium akzeptiert) |
| `packageId` | `string` | ja | `CanonicalPublishPackage.id` |
| `target` | `PublishTarget` | ja | z. B. `"youtube"` |
| `status` | `PublishPackageStatus` | ja | Erwartet `published` oder `failed` (oder `publishing` bei async-Ack) |
| `platformRefs` | `PlatformPublishRefs \| null` | nein | Bei Erfolg |
| `error` | `PublishError \| null` | nein | Nur bei Misserfolg des Hauptmediums; Thumb-Probleme nie hier |
| `warnings` | `string[]` | ja | Default `[]` |
| `durationMs` | `number \| null` | nein | Adapter-Laufzeit |

**Teil-Erfolg YouTube (Thumb):** `ok: true`, `status: "published"`, `platformRefs.thumbnailSet: false`, `error: null`, plus menschenlesbarer Eintrag in `warnings[]` (z. B. Kanal nicht für Custom-Thumbs freigeschaltet). **Kein** `PublishError` und kein Fehlercode für fehlgeschlagenes Thumbnail — Thumb ist immer Warning-only.

### 2.2 `ValidationResult`

| Feld | Typ | Pflicht |
|------|-----|---------|
| `ok` | `boolean` | ja |
| `errors` | `PublishError[]` | ja |
| `warnings` | `string[]` | ja |

### 2.3 `PublishError.code` — gemeinsamer Katalog

Stabil, UPPER_SNAKE. Adapter dürfen Prefix nutzen (`YT_`, `IG_`, …).

| Code | `retryable` | Bedeutung |
|------|-------------|-----------|
| `VALIDATION_MISSING_ASSET` | false | `primaryMediaId` / Datei fehlt |
| `VALIDATION_ASSET_NOT_READY` | false | Asset-Status ≠ `ready` |
| `VALIDATION_QUALITY` | false | Qualität unter Policy ohne `allowLowQuality` |
| `VALIDATION_PAYLOAD` | false | Pflichtfelder Payload / Titel leer |
| `VALIDATION_TARGET_MISMATCH` | false | `package.target` ≠ Adapter |
| `AUTH_NOT_CONFIGURED` | false | OAuth-Client/Credentials fehlen |
| `AUTH_NOT_AUTHORIZED` | false | Kein Refresh-Token / Consent |
| `AUTH_SCOPE_MISSING` | false | Scope reicht nicht für Upload |
| `AUTH_DENIED` | false | 403 access_denied / Testing ohne Testnutzer |
| `AUTH_EXPIRED` | true | Token refresh nötig/fehlgeschlagen transient |
| `QUOTA_EXCEEDED` | true | Plattform-Quota / Rate limit |
| `NETWORK` | true | Failed to fetch / Timeout |
| `UPSTREAM_5XX` | true | Google/Meta Serverfehler |
| `UPSTREAM_4XX` | false | Sonstiger Client-Fehler Upstream |
| `IDEMPOTENT_REPLAY` | false | Kein Fehler — gleicher Key schon published (Result ok) |
| `CANCELLED` | false | Job abgebrochen |
| `INTERNAL` | true | Unerwarteter Adapter-Fehler |
| `YT_UPLOAD_INIT_FAILED` | false/true | Resumable Session fehlt/fehlschlägt |
| `YT_UPLOAD_PUT_FAILED` | true | Video-PUT fehlgeschlagen |
| `YT_INVALID_PRIVACY` | false | Ungültiger `privacyStatus` |

Hinweis: Fehlgeschlagenes `thumbnails.set` ist **kein** Katalog-Code — nur `warnings[]` + `thumbnailSet: false` (siehe Teil-Erfolg oben).

`PublishError`-Shape: siehe Asset-Spec (`code`, `message`, `retryable`, `httpStatus`, `details`).

---

## 3. Interface `PublishAdapter`

TypeScript-Soll (Manager später z. B. `lib/publish/types.ts`):

```ts
interface PublishAdapter {
  readonly target: PublishTarget;

  /**
   * Sync-Prüfung **ohne Netzwerk**: Assets vorhanden/`ready`, Payload-Form,
   * Qualitäts-Policy, Target-Match. Keine Token-Calls, keine Upstream-HTTP.
   */
  validate(pkg: CanonicalPublishPackage): Promise<ValidationResult>;

  /**
   * Netzwerk-Schritt **vor** Upload: OAuth/Credentials laden, Token refresh,
   * Scope prüfen, optional leichtes Upstream-Ping. Liefert `AUTH_*` / `NETWORK`.
   */
  preflight(pkg: CanonicalPublishPackage): Promise<ValidationResult>;

  /**
   * Veröffentlicht das Package.
   * Darf lange laufen — Aufrufer ist Job-Runner, nicht der Browser-Request.
   * Muss Idempotenz über pkg.idempotencyKey respektieren.
   * Erwartet: `validate` und `preflight` bereits ok (oder ruft sie selbst auf).
   */
  publish(pkg: CanonicalPublishPackage): Promise<PublishResult>;

  /** Optional: Status bei der Plattform nachschlagen. */
  getStatus?(
    entityId: string,
    platformExternalId: string,
  ): Promise<PublishResult>;

  /** Optional: Soft-Rücknahme wo die API es erlaubt (nicht alle Targets). */
  unpublish?(
    entityId: string,
    platformExternalId: string,
  ): Promise<PublishResult>;
}
```

### Port für den Kern / Job-Runner

```ts
interface PublishPort {
  getAdapter(target: PublishTarget): PublishAdapter;
  validate(pkg: CanonicalPublishPackage): Promise<ValidationResult>;
  preflight(pkg: CanonicalPublishPackage): Promise<ValidationResult>;
  publish(pkg: CanonicalPublishPackage): Promise<PublishResult>;
}
```

`PublishPort.publish` ruft nacheinander `validate` → `preflight` → `getAdapter(pkg.target).publish(pkg)` (oder delegiert nur `publish`, wenn der Adapter intern validiert/preflightet).

---

## 4. Methoden-Semantik

| Methode | Eingabe | Erfolg | Fehler |
|---------|---------|--------|--------|
| `validate` | Package | `ok: true` — lokal ok; Package darf auf `validated` | nur `VALIDATION_*` (kein Netzwerk, keine `AUTH_*`) |
| `preflight` | Package (typisch nach `validate`) | `ok: true` — Auth/Token/Scope ok | `AUTH_*`, `NETWORK`, ggf. `QUOTA_EXCEEDED` |
| `publish` | Package (`validated` oder `queued`) | `PublishResult.ok`, `platformRefs` | `PublishResult.ok: false`, `error` gesetzt |
| `getStatus` | entity + externalId | Gespiegelter Status | `UPSTREAM_*` / `AUTH_*` |
| `unpublish` | entity + externalId | Plattform-spezifisch | `UPSTREAM_4XX` wenn ununterstützt |

**Idempotenz:** Bei bekanntem erfolgreichem Publish mit gleichem `idempotencyKey` → `ok: true`, bestehendes `platformRefs`, kein zweiter Upload (`IDEMPOTENT_REPLAY` nur in Logs/Warnings, nicht als Failure).

**Credentials:** Adapter liest `EntityCredential` / OAuth-Store der Entity — nie aus dem Package.

---

## 5. YouTube-Pilot (`YouTubePublishAdapter`)

### 5.1 Voraussetzungen

**`validate` (ohne Netzwerk)**

| Check | Fehlercode |
|-------|------------|
| Primary-Asset `kind=video`, `status=ready`, Datei lokal lesbar | `VALIDATION_*` |
| Qualität akzeptabel oder `payload.allowLowQuality` | `VALIDATION_QUALITY` |
| Titel non-empty ≤100; Payload-Form | `VALIDATION_PAYLOAD` |
| `package.target === "youtube"` | `VALIDATION_TARGET_MISMATCH` |

**`preflight` (Netzwerk / Credential-Store)**

| Check | Fehlercode |
|-------|------------|
| OAuth-Client konfiguriert | `AUTH_NOT_CONFIGURED` |
| Refresh-Token vorhanden | `AUTH_NOT_AUTHORIZED` |
| Scope enthält `youtube.upload` | `AUTH_SCOPE_MISSING` |
| Access-Token refresh / leichtes Upstream-Ping | `AUTH_EXPIRED`, `AUTH_DENIED`, `NETWORK`, … |

### 5.2 Ablauf `publish`

1. `validate` (lokal)  
2. `preflight` (Auth/Token)  
3. Idempotency-Lookup  
4. Resumable `videos.insert` (snippet + status)  
5. Optional `thumbnails.set` (JPEG bevorzugt) — Fehler nur als `warnings[]`, nie als `error`  
6. `PublishResult` bauen; Package → `published` / `failed`

Mapping Loop-heute → Spec: `pipeline/youtube_upload.py` (`upload_video_file`, `friendly_google_error`) wird später hinter diesen Adapter gezogen — **kein** Direktaufruf aus Manager-UI.

### 5.3 YouTube-spezifische Rückgaben

Erfolg:

```json
{
  "ok": true,
  "packageId": "pkg_yt_01JEXAMPLE",
  "target": "youtube",
  "status": "published",
  "platformRefs": {
    "externalId": "dQw4w9WgXcQ",
    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "studioUrl": "https://studio.youtube.com/video/dQw4w9WgXcQ/edit",
    "thumbnailSet": true,
    "raw": null
  },
  "error": null,
  "warnings": [],
  "durationMs": 84000
}
```

Fehler Testing 403:

```json
{
  "ok": false,
  "packageId": "pkg_yt_01JEXAMPLE",
  "target": "youtube",
  "status": "failed",
  "platformRefs": null,
  "error": {
    "code": "AUTH_DENIED",
    "message": "Google 403 access_denied — OAuth-App im Testmodus: Testnutzer hinzufügen.",
    "retryable": false,
    "httpStatus": 403,
    "details": "access_denied"
  },
  "warnings": [],
  "durationMs": 1200
}
```

### 5.4 YouTube HTTP → Code

| Upstream | Code | retryable |
|----------|------|-----------|
| 401 / invalid_grant | `AUTH_EXPIRED` oder `AUTH_NOT_AUTHORIZED` | teils |
| 403 access_denied | `AUTH_DENIED` | false |
| 403 quota / rateLimitExceeded | `QUOTA_EXCEEDED` | true |
| 4xx sonst | `UPSTREAM_4XX` oder `YT_*` | false |
| 5xx | `UPSTREAM_5XX` | true |
| Thumb 403 (Custom thumbs) | — kein Error-Code | n/a — nur `warnings[]` + `thumbnailSet: false` |

---

## 6. Stub-Adapter (noch nicht Pilot)

Gleiche `PublishAdapter`-Schnittstelle; `publish` liefert bis zur Implementierung:

```json
{
  "ok": false,
  "status": "failed",
  "error": {
    "code": "INTERNAL",
    "message": "Adapter nicht implementiert",
    "retryable": false,
    "httpStatus": null,
    "details": "target=instagram"
  }
}
```

Oder eigener Code später: `ADAPTER_NOT_IMPLEMENTED` (dann Katalog erweitern).

| Target | Nächster Fokus |
|--------|----------------|
| `instagram` | Scope `instagram_business_content_publish` opt-in |
| `spotify` | Artists / Canvas TBD |
| `shopify_media` | Files API — **nicht** Funnel-Metafeld |

---

## 7. Job-Runner-Vertrag (kurz)

| Schritt | Aktion |
|---------|--------|
| 1 | Package `validate` → bei ok `validated` → `queued`, `jobId` setzen |
| 2 | Worker: `preflight` dann `port.publish(pkg)` (oder `publish` inkl. beidem) |
| 3 | Bei `retryable` Fehler: Backoff, Status `publishing`/`queued` |
| 4 | Bei Erfolg/Fail: Package + Event `publish.succeeded` / `publish.failed` |
| 5 | Prozessfluss liest echte Job-/Package-Zustände |

Sync vs. Hintergrund: **Pilot-Empfehlung** — UI startet nur Job; `publish` läuft nie im Browser-Request (große Videos).

---

## 8. Abgrenzung

| Nicht hier | Wo |
|------------|-----|
| Feld-Schemas Assets/Packages | `docs/specs/canonical-media-assets.md` |
| Funnel PDP Publish | Manager `lib/product-funnel/publish.ts` |
| YouTube Research API-Key | Loop/Manager Research — anderer Scope |
| Channels Marketplace Listings | `docs/CHANNELS_MODULE.md` |
