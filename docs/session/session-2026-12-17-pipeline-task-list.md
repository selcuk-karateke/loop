# Pipeline-Aufgabenliste (aus Sitzungsnotizen 17.12.2026)

Jede Aufgabe steht für sich — keine Reihenfolge / Abhängigkeiten angenommen.
Format: Was · betroffene Datei(en).

---

## Job Progress — Sektions-Prozente + Zeitschätzungen

1. Job-Progress-Payload um getrennte Sektionsfelder erweitern (Warteschlange, Upload, Metadaten, …) statt einer einzigen `progress_percent`-Zahl — `pipeline/api.py`.
2. Pro Sektion eigene Prozentzahl (auch mit Dezimalstellen) in die Job-API schreiben — `pipeline/api.py`.
3. Pro Sektion eine Zeitschätzung (ETA / vergangen / Gesamt) in die Job-API schreiben — `pipeline/api.py`.
4. Job-Progress-UI so ändern, dass pro Sektion eigene Prozent- und Zeitwerte gerendert werden — `web/src/App.tsx` (bzw. Job-Progress-Komponente dort).
5. Langvideo-/Full-Job so instrumentieren, dass Warteschlangen-Anteil eigene Prozent+ETA meldet — `pipeline/api.py` (`_spawn_run_job` / Full-Worker).
6. Upload-Schritte (z. B. YouTube/Media) so instrumentieren, dass der Upload-Anteil eigene Prozent+ETA meldet — `pipeline/api.py` / `pipeline/youtube_upload.py`.
7. Metadaten-Schritte (Titelbild, Package-Copy, Autofix) so instrumentieren, dass der Metadaten-Anteil eigene Prozent+ETA meldet — `pipeline/api.py` / `pipeline/publish/youtube_metadata.py`.

## Live Log — Funktion, Erfolg, Warnung, Error

8. Jeden Live-Log-Eintrag um den konkreten Funktions-/Schrittnamen erweitern — `pipeline/api.py` (`_append_job_log` / Job-`log_lines`).
9. Jeden Live-Log-Eintrag um Status-Klasse Erfolg / Warnung / Error kennzeichnen — `pipeline/api.py`.
10. Live-Log-UI so ändern, dass Funktionsname und Status (Erfolg/Warnung/Error) pro Zeile sichtbar sind statt nur „läuft“ — `web/src/App.tsx` / Activity-Log (`web/src/chrome/ActivityLog.tsx`).

## Restzeit — echter Timer

11. Label „Minute X von Y“ von festem Fortschritts-Text auf gemessene Laufzeit/ETA umstellen — `pipeline/api.py` (Progress-Steps beim Full-/xfade-Pfad).
12. UI-Restzeit aus Job-Timestamps bzw. ETA-Feldern berechnen und aktualisieren, nicht den Roh-Label als Timer anzeigen — `web/src/App.tsx`.

## Finalize — kein stiller FFmpeg-Fallback

13. Vor dem Aufruf von `finalize_seedance_draft` `HIGGSFIELD_ALLOW_HTTP` und API-Key prüfen und bei Fehlen hart fehlschlagen — `pipeline/higgsfield.py` (`ensure_native_1080_loop` / Aufrufpfad).
14. Stillen FFmpeg-Upscale-Fallback nach fehlgeschlagenem Finalize entfernen oder nur noch bei explizitem Opt-in (`local_ffmpeg_1080p` / `allow_ffmpeg_upscale`) erlauben — `pipeline/higgsfield.py` / `pipeline/assemble.py`.
15. Fehlermeldung bei fehlendem Finalize-HTTP klar an Job/UI durchreichen, ohne als „Langvideo ok“ zu enden — `pipeline/api.py` / `pipeline/assemble.py`.

## Weitere aus den Notizen (ohne Fokus-Schwerpunkt, aber einzeln)

16. Job-Progress-Prozent mit Dezimalstellen (z. B. 88,4) ausgeben — `pipeline/api.py` + `web/src/App.tsx`.
17. Bei langen Jobs 2–4 Unterschritt-Zeilen parallel zur Prozentzahl anzeigen — `pipeline/api.py` + `web/src/App.tsx`.
18. Szenen-Prompt-/Variantenqualität prüfen und Leads ohne themenfremde Motive halten — `pipeline/higgsfield.py` (`SCENE_OPTION_VARIANTS`) / `pipeline/prompt_builder.py`.
19. Clip-Motion (Zoom/Push) gegen Seam-/Übergangsregeln abstimmen — `pipeline/prompt_builder.py` / Assemble-Übergangspfad `pipeline/assemble.py`.

---

Quellen: `session-2026-12-17-bugs-and-architecture.md`, `job-progress-decimals-note.md`.
