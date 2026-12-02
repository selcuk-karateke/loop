# Spec: CanonicalMediaAsset & CanonicalPublishPackage

Stand: 2026-12-02 (Europe/Berlin) · Status: **draft** · Keine Implementierung in diesem Doc  
Orientierung: Manager `lib/integration-types.ts` (`CanonicalProduct` u. a.), Plan `docs/shop-manager-content-integration-plan.md`  
Host langfristig: `DachPRO/manager` (Entity-Scope). Content-Publish ist **getrennt** von Commerce-Capabilities.

## Ziel

Quellenneutrales Datenmodell für Content-Medien und Publish-Pakete: ein `CanonicalMediaAsset` pro Video, Bild, Caption oder Thumb; ein `CanonicalPublishPackage` pro Zielplattform und Publish-Versuch. Felder, Status und Beispiele sind verbindlich für spätere Typen in Manager (`lib/integration-types.ts`) und für Adapter hinter `docs/specs/publish-interface.md`. Diese Spec implementiert nichts — sie legt nur die kanonischen Formen fest.

---

## Konventionen (wie Integration Layer)

| Regel | Bedeutung |
|-------|-----------|
| IDs | Stabile interne IDs (UUID/CUID); Plattform-IDs nur in `externalId` / `platformRefs` |
| Zeiten | ISO-8601 UTC Strings (`createdAt`, `updatedAt`, …) |
| `entityId` | Pflicht — Multi-Tenant wie Manager-Entity |
| `source` | Herkunft des Assets (nicht zwingend Zielplattform) |
| Keine Secrets | Tokens nie im Asset/Package |

Erweiterung `IntegrationSource` (Soll, später im Manager):

```ts
type IntegrationSource =
  | "shopify" | "amazon" | "gambio" | "marktplatz"
  | "nextcloud" | "google" | "meta" | "other"
  // Content-Erweiterungen:
  | "loop" | "manual_upload" | "generated" | "youtube" | "instagram" | "spotify";
```

---

## 1. CanonicalMediaAsset

Ein speicherbares Medienobjekt (Video, Bild, Caption-Text, Thumb). Caption ist ein Asset vom Typ `caption` (Textpayload), damit Packages referenzieren statt zu duplizieren.

### 1.1 Felder

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `id` | `string` | ja | Interne Asset-ID |
| `entityId` | `string` | ja | Manager-Entity / Shop |
| `source` | `IntegrationSource` | ja | Herkunft (z. B. `loop`, `shopify`, `generated`) |
| `externalId` | `string` | ja | ID in der Quelle (Run-Pfad, Shopify GID, Datei-Key); bei neu: gleich `id` |
| `kind` | `"video" \| "image" \| "caption" \| "thumb"` | ja | Asset-Art |
| `status` | `"draft" \| "ready" \| "archived" \| "failed"` | ja | Lebenszyklus vor Publish |
| `productId` | `string \| null` | nein | Interner Bezug zu `CanonicalProduct.id` |
| `productExternalId` | `string \| null` | nein | Shopify/GID o. Ä. |
| `variantExternalId` | `string \| null` | nein | Optional Variante |
| `title` | `string \| null` | nein | Anzeigename / Dateititel |
| `mimeType` | `string \| null` | bedingt | Pflicht bei `video`/`image`/`thumb` (z. B. `video/mp4`, `image/jpeg`) |
| `byteSize` | `number \| null` | nein | Bytes |
| `storage` | `MediaStorageRef` | ja | Wo die Bytes/Text liegen |
| `technical` | `MediaTechnicalMeta \| null` | nein | Auflösung, Dauer, Codec … |
| `text` | `string \| null` | bedingt | Pflicht bei `kind === "caption"` (Plaintext; max. plattformabhängig gekürzt beim Publish) |
| `language` | `string \| null` | nein | BCP-47, Default oft `de` |
| `tags` | `string[]` | ja | Default `[]` — thematische Tags am Asset |
| `checksumSha256` | `string \| null` | nein | Integrität / Dedup |
| `createdAt` | `string` | ja | ISO UTC |
| `updatedAt` | `string` | ja | ISO UTC |

#### `MediaStorageRef`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `provider` | `"local_path" \| "url" \| "s3" \| "shopify_files" \| "manager_blob"` | ja | Speicherart |
| `uri` | `string` | ja | Pfad oder URL (keine Signed-URL mit Secrets persistieren) |
| `contentHash` | `string \| null` | nein | Optional zusätzlich zu `checksumSha256` |

#### `MediaTechnicalMeta`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `width` | `number \| null` | nein | Pixel |
| `height` | `number \| null` | nein | Pixel |
| `durationSeconds` | `number \| null` | nein | Video |
| `fps` | `number \| null` | nein | Video |
| `codec` | `string \| null` | nein | z. B. `h264` |
| `qualityLabel` | `string \| null` | nein | z. B. `full_1080p`, `final_loop_1080p`, `draft_preview` (Loop) |
| `acceptableForPublish` | `boolean \| null` | nein | Policy-Hinweis (1080p first) |

### 1.2 Status-Semantik

| Status | Bedeutung |
|--------|-----------|
| `draft` | Unvollständig oder Zwischenstand |
| `ready` | Für Package/Publish verwendbar |
| `failed` | Generierung/Validierung fehlgeschlagen |
| `archived` | Nicht mehr für neue Publishes |

### 1.3 Beispiel: Video + Thumb + Caption (Loop-Run)

```json
{
  "id": "asset_vid_01JEXAMPLE",
  "entityId": "entity_dachpro_demo",
  "source": "loop",
  "externalId": "runs/sanfter-schlaf-20261202/out/full_1min_1080p.mp4",
  "kind": "video",
  "status": "ready",
  "productId": "prod_can_01",
  "productExternalId": "gid://shopify/Product/123",
  "variantExternalId": null,
  "title": "Sanfter Schlaf | Gentle Sleep",
  "mimeType": "video/mp4",
  "byteSize": 24244952,
  "storage": {
    "provider": "local_path",
    "uri": "runs/sanfter-schlaf-20261202/out/full_1min_1080p.mp4",
    "contentHash": null
  },
  "technical": {
    "width": 1920,
    "height": 1080,
    "durationSeconds": 60,
    "fps": 30,
    "codec": "h264",
    "qualityLabel": "full_1080p",
    "acceptableForPublish": true
  },
  "text": null,
  "language": "de",
  "tags": ["sleep", "ambient", "rain"],
  "checksumSha256": "a1b2c3…",
  "createdAt": "2026-12-02T09:00:00.000Z",
  "updatedAt": "2026-12-02T09:05:00.000Z"
}
```

```json
{
  "id": "asset_thumb_01JEXAMPLE",
  "entityId": "entity_dachpro_demo",
  "source": "loop",
  "externalId": "runs/sanfter-schlaf-20261202/out/thumbnail.png",
  "kind": "thumb",
  "status": "ready",
  "productId": "prod_can_01",
  "productExternalId": "gid://shopify/Product/123",
  "title": "Thumbnail",
  "mimeType": "image/png",
  "byteSize": 420000,
  "storage": {
    "provider": "local_path",
    "uri": "runs/sanfter-schlaf-20261202/out/thumbnail.png",
    "contentHash": null
  },
  "technical": {
    "width": 1280,
    "height": 720,
    "durationSeconds": null,
    "fps": null,
    "codec": null,
    "qualityLabel": null,
    "acceptableForPublish": true
  },
  "text": null,
  "language": "de",
  "tags": [],
  "checksumSha256": null,
  "createdAt": "2026-12-02T09:00:00.000Z",
  "updatedAt": "2026-12-02T09:01:00.000Z"
}
```

```json
{
  "id": "asset_cap_01JEXAMPLE",
  "entityId": "entity_dachpro_demo",
  "source": "loop",
  "externalId": "runs/sanfter-schlaf-20261202/out/description.txt",
  "kind": "caption",
  "status": "ready",
  "productId": "prod_can_01",
  "productExternalId": "gid://shopify/Product/123",
  "title": "Beschreibung",
  "mimeType": "text/plain",
  "byteSize": null,
  "storage": {
    "provider": "local_path",
    "uri": "runs/sanfter-schlaf-20261202/out/description.txt",
    "contentHash": null
  },
  "technical": null,
  "text": "Sanfter Regen und Kaminfeuer für erholsamen Schlaf.\n\nTags: sleep, ambient, rain",
  "language": "de",
  "tags": ["sleep", "ambient"],
  "checksumSha256": null,
  "createdAt": "2026-12-02T09:00:00.000Z",
  "updatedAt": "2026-12-02T09:02:00.000Z"
}
```

---

## 2. CanonicalPublishPackage

Paket für **einen** Publish-Versuch auf **eine** Zielplattform. Referenziert Assets; trägt plattformspezifischen Payload und Publish-Status.

### 2.1 Felder

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `id` | `string` | ja | Package-ID |
| `entityId` | `string` | ja | Manager-Entity |
| `target` | `PublishTarget` | ja | Zielplattform |
| `status` | `PublishPackageStatus` | ja | Lifecycle |
| `title` | `string` | ja | Titel (max. plattformabhängig, z. B. YT 100) |
| `description` | `string` | ja | Beschreibung / Caption-Fallback |
| `tags` | `string[]` | ja | Default `[]`, max. plattformabhängig (YT ≤15) |
| `language` | `string \| null` | nein | BCP-47 |
| `productId` | `string \| null` | nein | `CanonicalProduct.id` |
| `productExternalId` | `string \| null` | nein | Commerce-GID |
| `assets` | `PublishAssetRefs` | ja | Referenzen auf Media-Assets |
| `payload` | `PublishPayload` | ja | Zielspezifische Felder (diskriminiert über `target`) |
| `jobId` | `string \| null` | nein | Content-Job / Cron-Run-ID |
| `idempotencyKey` | `string` | ja | Verhindert Doppel-Upload bei Retry |
| `platformRefs` | `PlatformPublishRefs \| null` | nein | IDs/URLs nach Erfolg |
| `error` | `PublishError \| null` | nein | Letzter Fehler (siehe Publish-Interface-Spec) |
| `warnings` | `string[]` | ja | Default `[]` — nicht-blockierend |
| `createdAt` | `string` | ja | ISO UTC |
| `updatedAt` | `string` | ja | ISO UTC |
| `publishedAt` | `string \| null` | nein | Zeitpunkt erfolgreichen Publish |

#### `PublishTarget`

```ts
type PublishTarget =
  | "youtube"
  | "instagram"
  | "spotify"
  | "shopify_media"; // z. B. Files/Metafield — getrennt von Funnel-PDP-Publish
```

#### `PublishPackageStatus`

| Status | Bedeutung |
|--------|-----------|
| `draft` | Editierbar, noch nicht freigegeben |
| `validated` | Prüfungen ok (Assets ready, Pflichtfelder) |
| `queued` | Im Job-Runner |
| `publishing` | Adapter läuft |
| `published` | Zielplattform bestätigt |
| `failed` | Endgültig fehlgeschlagen (siehe `error`) |
| `cancelled` | Abgebrochen |

#### `PublishAssetRefs`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `primaryMediaId` | `string` | ja | Hauptvideo oder Hauptbild (`CanonicalMediaAsset.id`) |
| `thumbnailId` | `string \| null` | nein | Thumb-Asset |
| `captionId` | `string \| null` | nein | Caption-Asset; sonst `description` am Package |
| `extraMediaIds` | `string[]` | ja | Default `[]` — Karussell / B-roll |

#### `PublishPayload` (YouTube-Pilot)

```ts
type PublishPayload =
  | PublishPayloadYouTube
  | PublishPayloadInstagram // später
  | PublishPayloadSpotify   // später
  | PublishPayloadShopifyMedia; // später

interface PublishPayloadYouTube {
  target: "youtube";
  privacyStatus: "private" | "unlisted" | "public";
  categoryId: string; // Default "10"
  allowLowQuality: boolean; // Default false — Draft nur mit Opt-in
  selfDeclaredMadeForKids: boolean; // Default false
  defaultLanguage?: string; // z. B. "de"
  defaultAudioLanguage?: string;
}
```

Stub-Payloads (nur Form, Felder später):

```ts
interface PublishPayloadInstagram {
  target: "instagram";
  mediaType: "reel" | "feed_video" | "carousel";
  // …
}

interface PublishPayloadSpotify {
  target: "spotify";
  // Artists / Canvas — TBD
}

interface PublishPayloadShopifyMedia {
  target: "shopify_media";
  // Files API / product media — TBD; nicht Product-Funnel-Metafeld
}
```

#### `PlatformPublishRefs`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `externalId` | `string` | ja | z. B. YouTube `videoId` |
| `url` | `string \| null` | nein | Watch-/Permalink-URL |
| `studioUrl` | `string \| null` | nein | Studio/Edit |
| `thumbnailSet` | `boolean \| null` | nein | Custom-Thumb gesetzt? |
| `raw` | `Record<string, unknown> \| null` | nein | Adapter-Rest (ohne Secrets) |

#### `PublishError`

| Feld | Typ | Pflicht | Beschreibung |
|------|-----|---------|--------------|
| `code` | `string` | ja | Stabiler Code — Katalog in `docs/specs/publish-interface.md` |
| `message` | `string` | ja | Menschenlesbar, DE erlaubt |
| `retryable` | `boolean` | ja | Job darf retryen? |
| `httpStatus` | `number \| null` | nein | Upstream HTTP |
| `details` | `string \| null` | nein | Gekürztes Upstream-Detail, keine Tokens |

### 2.2 Fehlerbehandlung (Package-Ebene)

| Situation | `status` | `error` | Verhalten |
|-----------|----------|---------|-----------|
| Validierung fehlgeschlagen | `failed` oder bleibt `draft` | `VALIDATION_*` | Kein Adapter-Call |
| Transient (Netz/5xx/Quota kurz) | `publishing` → Retry → ggf. `failed` | `retryable: true` | Job-Runner |
| Permanent (403 Testing, Scope) | `failed` | `retryable: false` | UI + Consent |
| Video ok, Thumb fehlgeschlagen | `published` | **immer** `error: null` | `platformRefs.thumbnailSet: false` + Eintrag in `warnings[]` (kein `PublishError`, auch kein `YT_THUMBNAIL_FAILED`) |
| Doppel-Retry gleicher Key | `published` (Idempotent) | null | Bestehende `platformRefs` zurück |

### 2.3 Beispiel: YouTube-Package

```json
{
  "id": "pkg_yt_01JEXAMPLE",
  "entityId": "entity_dachpro_demo",
  "target": "youtube",
  "status": "validated",
  "title": "Sanfter Schlaf | Gentle Sleep",
  "description": "Sanfter Regen und Kaminfeuer für erholsamen Schlaf.",
  "tags": ["sleep", "ambient", "rain"],
  "language": "de",
  "productId": "prod_can_01",
  "productExternalId": "gid://shopify/Product/123",
  "assets": {
    "primaryMediaId": "asset_vid_01JEXAMPLE",
    "thumbnailId": "asset_thumb_01JEXAMPLE",
    "captionId": "asset_cap_01JEXAMPLE",
    "extraMediaIds": []
  },
  "payload": {
    "target": "youtube",
    "privacyStatus": "private",
    "categoryId": "10",
    "allowLowQuality": false,
    "selfDeclaredMadeForKids": false,
    "defaultLanguage": "de",
    "defaultAudioLanguage": "de"
  },
  "jobId": null,
  "idempotencyKey": "entity_dachpro_demo:pkg_yt_01JEXAMPLE:v1",
  "platformRefs": null,
  "error": null,
  "warnings": [],
  "createdAt": "2026-12-02T09:10:00.000Z",
  "updatedAt": "2026-12-02T09:10:00.000Z",
  "publishedAt": null
}
```

Beispiel nach Publish (Thumb fehlgeschlagen):

```json
{
  "status": "published",
  "platformRefs": {
    "externalId": "dQw4w9WgXcQ",
    "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "studioUrl": "https://studio.youtube.com/video/dQw4w9WgXcQ/edit",
    "thumbnailSet": false,
    "raw": null
  },
  "error": null,
  "warnings": [
    "Thumbnail fehlgeschlagen: Kanal nicht für individuelle Vorschaubilder freigeschaltet"
  ],
  "publishedAt": "2026-12-02T09:25:00.000Z"
}
```

---

## 3. Events (Soll, analog `IntegrationEvent`)

```ts
type ContentIntegrationEventType =
  | "media.created"
  | "media.updated"
  | "media.archived"
  | "publish.queued"
  | "publish.succeeded"
  | "publish.failed";

interface ContentIntegrationEvent {
  type: ContentIntegrationEventType;
  source: IntegrationSource;
  entityId: string;
  payload: CanonicalMediaAsset | CanonicalPublishPackage;
  timestamp: string;
}
```

---

## 4. Abgrenzung

| Nicht Teil dieser Spec | Wo |
|------------------------|-----|
| Product-Funnel PDP-Metafeld-Publish | Manager `lib/product-funnel/publish.ts` |
| Commerce `products.write` | Integration Layer Capabilities |
| Job-Runner-API | Folgt; Package trägt nur `jobId` |
| `publish(package)`-Methoden | `docs/specs/publish-interface.md` |
