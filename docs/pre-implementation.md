# Vor der Umsetzung — verbindliche Korrekturen

**Loop bleibt eigenständig.** Fremd-Repos (Project Zero, BGM-Pipelines usw.) wurden hier nicht als Quelle übernommen; was sich daraus lohnt, bleibt offen. Langfristige Vision: geteilter Kern + dünne Plattform-Adapter — siehe `docs/architecture-shared-core.md` (Zero nicht hineinzwingen).

Diese sechs Punkte korrigieren die bisherige Liste und gelten **vor** dem nächsten Implementierungsschritt (Higgsfield-Worker, belastbarer Testlauf).

---

## 1. Rohdateien gezielt wiederverwenden

- `raw/` kann Dateien aus einem früheren Versuch enthalten.
- Das Manifest muss **je Datei** festhalten: Prompt, Modell, Einstellungen und Eingaben (Provenance).
- Bei Änderungen nur die **betroffenen** Dateien und davon abhängigen Freigaben erneuern — nicht blind alles neu generieren.

**Umsetzung:** `manifest.provenance[]` + `meta/provenance.json` (`pipeline/provenance.py`) — je Datei Prompt, Modell, Settings, Inputs, `request_id`, SHA-256. Bei Änderungen nur betroffene Artefakte + abhängige Freigaben erneuern.

---

## 2. Freigabe an die konkrete Vorschau binden

- `continue --yes` / Full-Render darf **nur** den freigegebenen Stand fortsetzen.
- Ändert sich Bild, Ton oder Mix → abhängige Freigaben erlöschen → **neue Vorschau** nötig.
- Nach einer **1080p-Finalisierung** den tatsächlichen Übergang (Bild + Ton) **erneut** prüfen, bevor das Langvideo aus dem finalen Loop gebaut wird.

**Umsetzung:** `manifest.approvals[]` speichert Datei-Hashes + Mix-Gains. `--yes` und `POST /full` prüfen Binding; `--yes` setzt **keine** Freigaben mehr.

---

## 3. Geräusche nur mit getrennten Spuren einzeln regelbar

- Liefert Seedance Regen und Kamin in **einer** gemeinsamen Tonspur, kann die App nur die **Gesamtlautstärke** dieser Spur gegenüber der Musik ändern — keine getrennten Gain-Regler pro Geräusch.
- Fehlt brauchbarer Ton → Run muss auf Ersatz warten **oder** ausdrücklich als **Testlauf mit Beispieldaten** weitergehen (markiert + Export-Freigabe).

**Umsetzung:** `audio_source=clip` → `clip_gain_db` (API + UI). `mix_mode` = `clip` | `stems`. Sample-Export weiter opt-in.

---

## 4. Kurze Wiederholung sauber bauen, dann verlängern

- `xfade` bearbeitet das **Bild**; **Audioübergänge** brauchen eine **eigene** Behandlung.
- `freezedetect` hilft bei der Diagnose, erkennt aber **keinen** sauberen Loop.
- Den fertigen kurzen **1080p-Loop** möglichst **ohne erneutes Video-Encoding** wiederholen (Stream-Copy / Concat).
- Die **Musik** separat in ihrem **eigenen Takt** loopen (nicht an den Video-Seam koppeln und „fertig“ nennen).

**Umsetzung:** Einmal `final_unit_1080p_video.mp4`, Langvideo per `concat_stream_copy` + separatem Audio-Bed; `audio_acrossfade_loop` für reine Audio-Loops. QC-Hinweis: freezedetect nur diagnostisch.

---

## 5. Unbeaufsichtigte Generierung als eigenen Einstieg prüfen

- Ein MCP-Plan (`generation_plan.json`) plus FFmpeg-Export belegen **keinen** automatischen Lauf.
- Dafür braucht es einen **Backend-Worker**, der Higgsfield **selbst** aufruft, den Job verfolgt und Medien speichert.
- Die **offizielle HTTP-API** (Open Higgsfield) ist der naheliegende Weg — nicht nur Cursor-MCP.

**Umsetzung:** `pipeline/higgsfield.py` + `sleep-video generate` + `POST /api/runs/{id}/generate` (submit/poll/download/finalize).

---

## 6. Eigene Entscheidungen kenntlich machen

| Entscheidung | Status | Quelle / Wert |
|--------------|--------|----------------|
| **Thumbnail ohne Text** | **Eigene Loop-Entscheidung** (Creator-Anleitung: oft 2–4 Wörter im Bild — hier bewusst weggelassen) | Theme `thumbnail_no_text` + `manifest.decisions` |
| **Ziel-Lautheit −16 LUFS** | **Eigene Wahl** (Theme/Mix) | `themes/regen-kamin.yaml` → `mix.target_lufs: -16` |
| **True-Peak-Grenzwert** | **Festgelegt** | `mix.true_peak_db: -1.5` |

---

## Erster belastbarer Test (Abnahmekriterium)

Ein echter Run mit:

1. Higgsfield-**Job-/Request-ID** (Bild und/oder Seedance-Draft),
2. freigegebener Prüfvorschau (gebunden an den konkreten Stand),
3. geprüftem **1080p**-Übergang (nach Finalisierung bzw. lokalem Final-Loop),
4. vollständigem **Exportordner** (`out/` mit MP4, Thumbnail ohne Text, Titel, Beschreibung).

Ohne diesen Nachweis gilt unbeaufsichtigte Generierung als **nicht** belegt.

**Stand 2026-12-02:** HTTP-Client auth + `/models` + Upload-URL ok; Submit Soul mit `HIGGSFIELD_API_KEY` → `403 not_enough_credits`. MCP-Konto (Cursor) kann parallel Credits haben — das belegt **nicht** den API-Key-Wallet. Worker-Pfad steht; belastbarer Job mit `request_id` wartet auf Guthaben **auf dem Open-API-Key**.
