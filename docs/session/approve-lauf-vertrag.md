# Vertrag: Approve-Lauf (Loop-Pipeline)

Spezifikation — kein Code.  
Gilt für den Pfad „Audio freigeben (Ja)“ → Draft erzeugen / freigeben (`POST …/audio/approve` und der synchrone Worker darunter).  
Jeder Verstoß gegen diesen Vertrag ist ein **harter Fehler**: Lauf stoppt, klare Meldung an Job/UI, **kein stiller Fallback**.

---

## 1) Eingaben

Der Approve-Lauf erwartet, dass vor dem Start alles Folgende vorhanden und gültig ist:

### Run-Kontext
- Ein existierender Run-Ordner (`runs/<run_id>/`).
- Manifest mit gewählter Szene (`scene_selected` / äquivalent) und Thema/Topic.
- Wizard-Schritt erlaubt Approve (Szene gewählt; Audio-Freigabe vom Nutzer explizit „Ja“).

### Pflicht-Dateien im Run (Raw)
- `raw/scene_still.png` — das Still der gewählten Szene.
- `raw/loop.mp4` — Seedance-Draft-Clip zur gewählten Szene (nicht ein Inbox-Altstand einer anderen Szene).
- Audio für den Mix, je nach gewählter Ambiente-Quelle:
  - Standard / Seedance-Clip: nach Extraktion `raw/sfx_clip.wav` (oder gleichwertige `raw/sfx_*.wav` / `raw/sfx_*.mp3`), **oder**
  - explizit konfigurierte Stem-/Sample-Beds, wenn die Quelle nicht „Clip“ ist.
- Musik-Bett, wenn Theme/Musik aktiv: `raw/music_bed.wav` (oder der Lauf erzeugt es nur, wenn die Spezifikation der Musikstufe das erlaubt und die Erzeugung dokumentiert fehlschlägt).

### Parameter
- `run_id`
- `scene_selected` (ID der gewählten Option)
- optional `music_gain_db` / `clip_gain_db` aus Wizard oder Request-Body
- `test_mode` nur wenn der Nutzer ausdrücklich Testlauf gewählt hat (dann gelten Sample-Regeln, die als Testlauf **markiert** sein müssen)

### Nicht als gültige Eingabe
- Fehlendes oder fremdes `loop.mp4` (falsche Szene / alter MCP-Inbox-Claim).
- Fehlendes `sfx_clip.wav`, wenn die Quelle Seedance-Clip ist und die Extraktion noch nicht gelaufen ist — Extraktion ist Teil der Reihenfolge (siehe §4), nicht optional.

---

## 2) Ausgaben

Bei Erfolg muss der Approve-Lauf liefern:

1. **Freigabe-Zustand:** Audio als freigegeben markiert (`audio_approved = true`).
2. **Draft-Artefakte:**
   - `preview/draft_30s.mp4` (30s-Prüfvorschau aus dem Loop)
   - zugehörige Seam-/QC-Artefakte, soweit die Draft-Stufe sie vorsieht (z. B. Seam-Check)
3. **Metadaten:**
   - Draft-Ergebnis im Wizard/Manifest (Pfad, Dauer, QC-Kernzahlen)
   - `draft_error` leer / null
   - Wizard-Schritt auf die Draft-/Vorschau-Stufe gesetzt (typisch Schritt 5)
4. **Job-Status:** completed, mit klarer Erfolgsmeldung (welche Funktion fertig wurde).
5. **Kein Fehlerstatus** in Job oder Wizard bezüglich dieses Approve-Laufs.

Fehlt eine dieser Ausgaben, gilt der Lauf als fehlgeschlagen — auch wenn Teil-Dateien entstanden sind.

---

## 3) Fehlerfälle (hart stoppen)

Jeder der folgenden Fälle **bricht den Lauf ab** und liefert eine **klare Fehlermeldung** (Job `failed` + Text für UI). Stille Fallbacks (Sample heimlich kopieren, alten Clip reclaimen, Draft ohne Ton bauen, Upscale als „ok“ verkaufen) sind **verboten**.

| Fall | Verhalten |
|------|-----------|
| Run/Manifest fehlt oder Szene nicht gewählt | Stopp: „Szene fehlt / nicht gewählt.“ |
| `scene_still.png` fehlt | Stopp: „scene_still.png fehlt.“ |
| `loop.mp4` fehlt | Stopp: „Seedance-Clip (loop.mp4) fehlt — zuerst Clip erzeugen.“ |
| Clip gehört nachweislich nicht zur gewählten Szene (Vertragsverletzung Inbox/Auswahl) | Stopp: „Clip passt nicht zur gewählten Szene.“ |
| Extraktion erforderlich, aber `loop.mp4` hat keinen Audiostream | Stopp: „Clip ohne Tonspur — Extraktion unmöglich.“ |
| Extraktion schlägt fehl (FFmpeg/IO) | Stopp: „Clip-Audio-Extraktion fehlgeschlagen: \<Grund\>.“ |
| Nach Extraktion fehlt weiterhin jedes SFX-Asset | Stopp: „Missing raw asset: sfx_clip / sfx_* — Assemble abgebrochen.“ |
| Pflicht-Musik fehlt und Erzeugung schlägt fehl | Stopp: „music_bed fehlt / Erzeugung fehlgeschlagen.“ |
| Assemble / `build_draft_30s` schlägt fehl | Stopp: „Draft-Assemble fehlgeschlagen: \<Grund\>.“ — `draft_error` gesetzt; kein „Audio ok“ ohne Draft, wenn Draft Teil dieses Approve-Vertrags ist. |
| Higgsfield für einen in diesem Lauf benötigten Schritt nicht erreichbar / nicht konfiguriert | Stopp: „Higgsfield nicht erreichbar / nicht konfiguriert: \<Grund\>.“ — kein heimlicher Sample- oder Offline-Ersatz. |
| Finalize ist Teil eines späteren Schritts und Vorbedingungen fehlen | siehe §5 — Stopp vor Finalize, kein stiller FFmpeg-Upscale. |

Testmodus: Nur wenn explizit aktiviert, dürfen Samples genutzt werden; der Run muss als Testlauf gekennzeichnet bleiben. Ohne Testmodus keine Samples als Ersatz für fehlende Roh-Assets.

---

## 4) Reihenfolge der Schritte

Strikte Reihenfolge — kein Schritt darf den nächsten überspringen:

1. **Vorbedingungen prüfen** — Run, Szene, `scene_still`, `loop.mp4` (und ggf. Testmodus-Flag).
2. **Loop sicherstellen** — nur wenn laut Vertrag erlaubt und nötig; kein Reclaim fremder Inbox-Ergebnisse.
3. **Clip-Audio extrahieren** (`loop.mp4` → `sfx_clip.wav`), sofern Ambiente-Quelle der Clip ist.  
   **Extraktion vor Assemble.** Ohne erfolgreiche Extraktion (oder gleichwertige vorhandene SFX-Stems) kein Assemble.
4. **Assemble Draft** (`build_draft_30s` / gleichwertig) → `preview/draft_30s.mp4` + Seam/QC.  
   **Assemble vor jeder Finalize-/1080p-Stufe.**
5. **Freigabe + Metadaten schreiben** — `audio_approved`, Draft-Ergebnis, `draft_error` löschen, Schritt setzen.
6. **Finalize (1080p native)** ist **nicht** Teil des reinen Audio-Approve-Drafts; wenn der Gesamtlauf später Finalize verlangt:  
   **Assemble/Draft-Freigabe vor Finalize**; Finalize nur nach §5.

Kurz: **Extraktion → Assemble → (später) Finalize.** Nie Finalize oder Full vor gültigem Draft-Assemble; nie Assemble vor fehlender Extraktion bei Clip-Quelle.

---

## 5) Vorbedingung Finalize (HIGGSFIELD_ALLOW_HTTP + API-Key)

**Status: erfüllt** (2026-12-17) — `require_finalize_http_ready` / `finalize_http_preflight` in `pipeline/higgsfield.py`; vor `finalize_seedance_draft` und vor dem Finalize-Zweig in `ensure_native_1080_loop`. Fehlendes HTTP/Key → harter `HiggsfieldError`, **kein** stiller FFmpeg-Upscale.

Bevor irgendein Finalize-Draft (native 1080p über Higgsfield Open API) aufgerufen wird:

1. Es muss geprüft sein, dass **`HIGGSFIELD_ALLOW_HTTP` freigeschaltet** ist (explizit erlaubt).
2. Es muss geprüft sein, dass ein gültiger **`HIGGSFIELD_API_KEY`** gesetzt ist.
3. Eine gültige **Seedance-Draft-Request-ID** muss vorliegen.

Fehlt eine dieser Vorbedingungen: **sofort Stopp** mit der klaren Meldung in der Art  
„Finalize braucht HIGGSFIELD_ALLOW_HTTP=1 und HIGGSFIELD_API_KEY — kein stiller FFmpeg-Upscale-Fallback.“ (bzw. fehlende Draft-UUID).  

**Verboten:** stiller Fallback auf FFmpeg-Upscale und trotzdem „Langvideo ok“ / „Finalize erledigt“. Upscale nur, wenn der Nutzer denselben Lauf **explizit** auf einen lokalen 1080p-Modus (Opt-in) gestellt hat — das ist ein anderer Vertrag, nicht der Default-Approve-/Finalize-Pfad.

---

## Abnahme dieses Vertrags

Ein Approve-Lauf gilt nur dann als vertragskonform, wenn:

- alle Pflicht-Eingaben erfüllt waren oder der Lauf mit klarer Meldung gestoppt hat,
- bei Erfolg Draft + Freigabe + leerer Fehlerstatus vorliegen,
- bei Misserfolg kein heimliches Weiterlaufen und keine stillen Ersatz-Assets ohne Testmodus-Kennzeichnung erfolgt sind,
- die Reihenfolge Extraktion → Assemble eingehalten wurde,
- Finalize ohne HTTP/Key nie „erfolgreich“ durch Upscale getarnt wurde.
