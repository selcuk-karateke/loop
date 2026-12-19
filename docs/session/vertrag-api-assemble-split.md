# Vertrag: Split `api.py` / `assemble.py` (Initialaufgabe)

Spezifikation — zuerst Grundgerüst, dann Code.  
Ziel laut Session 17.12.: Dateien **unter 200 Zeilen**, ein Pipeline-Schritt = eine Datei; MVC klar.

---

## 1) Initialaufgabe (was funktionieren muss)

Nach dem Split gilt unverändert:

1. `POST /api/runs`, Szenen, Seedance-Clip, Audio-Approve, Draft, Final-Loop, Full, Publish-Routen erreichbar.
2. Job-Polling: `progress_sections`, Live-Log (Funktion + ok/warn/error), ETA.
3. Approve-Vertrag (`approve-lauf-vertrag.md`) und Finalize-Hart-Fail bleiben gültig.
4. Kein Verhaltenswechsel „nebenbei“ — nur Verschieben von Code hinter stabile Imports.

**Abbruchkriterium:** Jeder Import-Zyklus oder fehlende Route = harter Fail vor Merge.

---

## 2) MVC-Grenze

| Schicht | Verantwortung | Wohin |
|---------|----------------|--------|
| **Model** | Manifest, Theme, Provenance, QC-JSON, Run-Dateien | `manifest.py`, `models.py`, `provenance.py`, Run-`meta/` |
| **View** | HTTP-Schemas, JSON-Payloads für UI, Static/Web | FastAPI-Routen dünn; `web/` |
| **Control** | Orchestrierung Jobs, Progress, Schritt-Worker | `job_runtime` / Schritt-Module; nicht UI-Logik in assemble |

`assemble.py` = **Control für FFmpeg-Stufen** (draft/final/full), nicht HTTP.  
`api.py` = **dünne Adapter** (Request → Control → Response).

---

## 3) Split-Reihenfolge (inkrementell)

1. **`pipeline/job_progress.py`** — reine ETA/Prozent/Section-Helfer (kein FastAPI).
2. **`pipeline/job_runtime.py`** — JOBS-Map, spawn, persist, live-log (später).
3. **`pipeline/run_access.py`** — `_load`, `_wizard`, `_run_payload` (später).
4. Schritt-Worker auslagern: `scenes`, `loop_generate`, `approve_draft`, `full` je Datei.
5. **`assemble.py`:** draft / final_loop / full in `assemble_draft.py`, `assemble_final.py`, `assemble_full.py` + dünnes Facade-`assemble.py`.

Stopp-Regel: Nach jedem Extrakt Import-Smoke + `GET /api/health`.

---

## 4) Nicht Teil dieses Vertrags

- Nano Banana / neue Bildmodelle
- Wizard.json-Umbau ohne neuen Vertrag
- Manager-Migration

---

## 5) Erfüllungsstand

| Schritt | Status |
|---------|--------|
| Vertrag geschrieben | **18.12.2026** |
| `job_progress.py` Extract | **erledigt** (Import-Smoke ok) |
| `job_runtime.py` (JOBS/progress/log/spawn) | **erledigt** |
| `run_store.py` + `run_payload.py` | **erledigt** (Model + View-DTO) |
| Assemble draft/final/full (+ plan/mix/common) | **erledigt** (Facade bleibt Import-Stabil) |
| Spawn / Schritt-Worker aus api | **erledigt** (Import-Smoke + `/api/health` 200). YouTube-/Plattform-Publish und Research-SSE bleiben route-lokal. |
