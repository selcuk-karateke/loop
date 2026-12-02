# Vor der Umsetzung — verbindliche Korrekturen

**Loop bleibt eigenständig.** Fremd-Repos (Project Zero, BGM-Pipelines usw.) wurden hier nicht als Quelle übernommen; was sich daraus lohnt, bleibt offen.

Diese sechs Punkte korrigieren die bisherige Liste und gelten **vor** dem nächsten Implementierungsschritt (Higgsfield-Worker, belastbarer Testlauf).

---

## 1. Rohdateien gezielt wiederverwenden

- `raw/` kann Dateien aus einem früheren Versuch enthalten.
- Das Manifest muss **je Datei** festhalten: Prompt, Modell, Einstellungen und Eingaben (Provenance).
- Bei Änderungen nur die **betroffenen** Dateien und davon abhängigen Freigaben erneuern — nicht blind alles neu generieren.

**Ist-Stand:** Manifest speichert Assets/Pfade und Wizard-Freigaben, aber **keine vollständige Per-File-Provenance** (Prompt/Modell/Inputs je Artefakt).

---

## 2. Freigabe an die konkrete Vorschau binden

- `continue --yes` / Full-Render darf **nur** den freigegebenen Stand fortsetzen.
- Ändert sich Bild, Ton oder Mix → abhängige Freigaben erlöschen → **neue Vorschau** nötig.
- Nach einer **1080p-Finalisierung** den tatsächlichen Übergang (Bild + Ton) **erneut** prüfen, bevor das Langvideo aus dem finalen Loop gebaut wird.

**Ist-Stand:** Wizard-Invalidierung bei Szenen-/Audio-/Mix-Änderung teilweise vorhanden; CLI `--yes` setzt Freigaben noch großzügig. Binding an konkrete Datei-Hashes/Versionen fehlt.

---

## 3. Geräusche nur mit getrennten Spuren einzeln regelbar

- Liefert Seedance Regen und Kamin in **einer** gemeinsamen Tonspur, kann die App nur die **Gesamtlautstärke** dieser Spur gegenüber der Musik ändern — keine getrennten Gain-Regler pro Geräusch.
- Fehlt brauchbarer Ton → Run muss auf Ersatz warten **oder** ausdrücklich als **Testlauf mit Beispieldaten** weitergehen (markiert + Export-Freigabe).

**Ist-Stand:** Clip-Pfad extrahiert `sfx_clip.wav`; Sample-Beds sind Fallback. UI kann bei Clip-Pfad keine Einzel-SFX trennen.

---

## 4. Kurze Wiederholung sauber bauen, dann verlängern

- `xfade` bearbeitet das **Bild**; **Audioübergänge** brauchen eine **eigene** Behandlung.
- `freezedetect` hilft bei der Diagnose, erkennt aber **keinen** sauberen Loop.
- Den fertigen kurzen **1080p-Loop** möglichst **ohne erneutes Video-Encoding** wiederholen (Stream-Copy / Concat).
- Die **Musik** separat in ihrem **eigenen Takt** loopen (nicht an den Video-Seam koppeln und „fertig“ nennen).

**Ist-Stand:** Seam-Checks und Musik-Seam-Preview existieren; Langvideo nutzt noch encoded Concat. Audio-Crossfade separat vom Video-xfade ist nicht als eigener, geprüfter Pfad abgeschlossen.

---

## 5. Unbeaufsichtigte Generierung als eigenen Einstieg prüfen

- Ein MCP-Plan (`generation_plan.json`) plus FFmpeg-Export belegen **keinen** automatischen Lauf.
- Dafür braucht es einen **Backend-Worker**, der Higgsfield **selbst** aufruft, den Job verfolgt und Medien speichert.
- Die **offizielle HTTP-API** (Open Higgsfield) ist der naheliegende Weg — nicht nur Cursor-MCP.

**Ist-Stand:** Plan beschrieben; **kein** ausführender Higgsfield-Client im Backend.

---

## 6. Eigene Entscheidungen kenntlich machen

| Entscheidung | Status | Quelle / Wert |
|--------------|--------|----------------|
| **Thumbnail ohne Text** | **Eigene Loop-Entscheidung** (Creator-Anleitung: oft 2–4 Wörter im Bild — hier bewusst weggelassen) | Export/Thumbnail-Pipeline |
| **Ziel-Lautheit −16 LUFS** | **Eigene Wahl** (Theme/Mix) | `themes/regen-kamin.yaml` → `mix.target_lufs: -16` |
| **True-Peak-Grenzwert** | **Festgelegt** | `mix.true_peak_db: -1.5` (Default auch in `assemble.py`) |

---

## Erster belastbarer Test (Abnahmekriterium)

Ein echter Run mit:

1. Higgsfield-**Job-/Request-ID** (Bild und/oder Seedance-Draft),
2. freigegebener Prüfvorschau (gebunden an den konkreten Stand),
3. geprüftem **1080p**-Übergang (nach Finalisierung bzw. lokalem Final-Loop),
4. vollständigem **Exportordner** (`out/` mit MP4, Thumbnail ohne Text, Titel, Beschreibung).

Ohne diesen Nachweis gilt unbeaufsichtigte Generierung als **nicht** belegt.
