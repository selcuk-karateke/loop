# Sitzung 17.12.2026 — konsolidierte Liste

Eine Liste aus allen Notizen und mündlichen Punkten des Abends (Anruf ab ~22:33 und zugehörige Chat-Aufträge).  
Alte Dateien bleiben bestehen; Quellen je Punkt in Klammern.

Quellen-Kürzel:
- **BA** = `session-2026-12-17-bugs-and-architecture.md`
- **JP** = `job-progress-decimals-note.md`
- **TL** = `session-2026-12-17-pipeline-task-list.md`
- **Call** = mündlich im Voice-Call / Chat 17.12.2026 Abend
- **Abgleich** = Nachtrag nach Abgleich Anruf ↔ Liste (17.12.2026 ~23:53)

---

## 1) Bugs (was kaputt ist)

1. **Job Progress hängt bei ~45 %** — Anzeige zeigt vielerorts 45 %, auch wenn Schritte fertig sind; bei 88/89 % bleibt sie minutenlang stehen ohne echte Unterschritte. *(BA)*
2. **Eine einzige Prozentzahl reicht nicht** — Warteschlange, Upload, Metadaten brauchen je eigene Prozentzahlen und Zeitschätzungen; sonst wirkt Fortschritt tot. *(BA, Call)* · **Teil-Status: Sektions-% gebaut** (ETA/Instrumentierung Upload/Metadaten noch offen).
3. **Prozent zu grob** — keine Dezimalstellen (Soll z. B. 88,4 %); bei langen Jobs fehlen 2–4 Unterschritt-Zeilen. *(BA, JP)* · **Teil-Status: Dezimalstellen in Sektionen**; Unterschritt-Zeilen noch offen.
4. **„Minute X von Y“ ist kein Timer** — fester Label-Wert statt echter Restzeit (Beispiel: „Minute 2 von 2“ lief ~8 Minuten). *(BA, Call)* · **Status: gefixt** (Wanduhr-ETA aus elapsed/progress + UI-Restzeit).
5. **Live Log nur „läuft“** — keine Aussage, welche Pipeline-Stufe/Funktion aktiv ist; Erfolg, Warnung und Error fehlen in der Anzeige. *(BA, Call)* · **Status: gefixt** (Funktion + Erfolg/Warnung/Error).
6. **Approve ohne Clip-Audio-Extraktion** — `_extract_clip_audio_if_present` fehlte im Approve-Zweig → `Missing raw assets` / fehlendes `sfx_clip.wav`. **Status: gefixt** (Extraktion in `_approve_audio_draft_sync`). *(BA, Call)*
7. **Seedance reclaimte alten Inbox-Clip** — `_invoke_mcp` mit `allow_inbox_claim=True` (Default) nahm `loop.result.json` statt der gewählten Szene. **Status: gefixt** (`allow_inbox_claim=False` + Inbox-Invalidate vor Seedance + Claim verweigert stale Results). *(BA, Call)*
8. **Cooler Night erzwang Regen** — Varianten-Lead mit „Regenlicht / Regen am Glas“ trotz See-/Nacht-Thema. **Status: Lead entschärft** (ohne Regen/Glas). *(BA, Call)*
9. **„minimaler Push-in“ in Creator-System-Regeln** — zusätzlich zum Seedance-Template in `CREATOR_SYSTEM_RULES`. **Status: aus Creator-Regeln entfernt** (Template unverändert). *(BA, Call)*
10. **Finalize stiller Fallback** — Fehler `Finalize braucht HIGGSFIELD_ALLOW_HTTP=1 und HIGGSFIELD_API_KEY` (`finalize_seedance_draft`); trotzdem FFmpeg-Upscale und Full-Job „ok“. **Status: gefixt** (`require_finalize_http_ready`; Vertrag §5 erfüllt). *(BA, Call)*
11. **Szenen-Bilder qualitativ schwach** — drei generierte Optionen sehen schlecht aus (Prompt-/Gen-Qualität). *(BA, Call)*
12. **Animation/Zoom passt nicht zu Übergängen** — Clip-Motion und Seam/Übergänge stimmen nicht. *(BA, Call)*
13. **Struktur hart→dynamisch hat Fehler vermehrt** — Umbau (hart kodierte Wizard-/Pipeline-Teile → dynamische Config/`wizard.json`) hat bestehende Fehler nicht geheilt, sondern **neue Brüche** eingeführt. Alte Version: Videogenerierung mit Auflösungsproblemen, aber **weniger Fehler insgesamt**. Kritik bleibt Architektur-Warnung: Dynamik ohne Vertrag ≠ Fortschritt. *(BA, Call, Abgleich)*
14. **Sanji-/Schlafvideo-Transkript** — Fundort YouTube: Sanji Nai-Chien „Sleeping Videos Made Me Generational Profit ($250/Day)“ (`https://www.youtube.com/watch?v=Ki_TRrjj1x4`); `chapters-14.md` ist nur Abbildung; keine „Medienordnung“-Datei gefunden. **Klarstellung (Call/Abgleich): Transkript = Info/Kontext, kein Bauplan.** Verträge und Pipeline-Spezifikation dürfen **nicht** vom Transkript abhängen. *(Call, Abgleich)*
15. **Thumbnail fehlt** — im heutigen Lauf kein Thumbnail im Run/`out/` trotz Bedarf (Upload/Packaging). **Status: gefixt** (`_ensure_thumbnail_after_clip` nach Clip/Szene). *(Call, Lauf 17.12.2026)* · **vidIQ:** siehe Abschnitt 4) Referenzen — nicht als Integrations-Aufgabe missverstehen.
16. **Fremdbild mitten im Video** — plötzlich ein Bild aus einer anderen Generierung; Designbruch, Animation stoppt. **Status: gefixt** (Inbox-Invalidate + Claim-Schutz; Assemble: Ken-Burns nur noch `scene_still.png`, keine ungewählten `scene_option_*.png`). *(Call, Lauf 17.12.2026)*
17. **Publish-Status in der UI verwirrend** — Statusanzeige beim Publish/Upload-Schritt ist unklar (was läuft, was freigegeben, was fertig). Nutzer kann den Stand nicht zuverlässig ablesen. *(Call, Abgleich)*
18. **„1080p Clip ändern“ ohne Erklärung** — UI-Aktion/Label ohne erkennbare Erklärung, was sich ändert und warum; Nutzer bleibt im Unklaren. *(Call, Abgleich)*
19. **UI zeigt alten Clip trotz neuer Auswahl** — Cooler Night gewählt, UI spielte weiter alten/Warm-Amber-Stand (Inbox-Reclaim / State). Mit Fix #7 verwandt; als UX-Bruch separat merken. *(Call)*
20. **YouTube-Upload: „Upload freigeben“ fehlte noch** — OAuth/Channel ok, Freigabe in der Oberfläche war der offene Punkt (Draft-Upload-Versuch abends). *(Call)*

---

## 2) Architektur-Regeln (Soll-Zustand laut Nutzer)

1. **`api.py` / `assemble.py` unter 200 Zeilen** — jeder Pipeline-Schritt eine eigene Datei. *(BA)*
2. **Prompts in Sprachdateien** — eine Datei pro Sprache; neue Texte, nicht nur Ordner umbenennen. *(BA)*
3. **Schritte einzeln testbar** — feste Verträge zwischen Stufen; Lauf bricht bei jedem Fehler ab, kein stilles Weiterlaufen. *(BA, Call)*
4. **Verträge nicht durch Nachbessern** — zuerst Initialaufgabe (was funktionieren muss) definieren, bestehendes Verhalten als Vertrag nehmen, **Grundgerüst bauen, bevor programmiert wird**. *(BA, Call)* · Beispiel: `approve-lauf-vertrag.md`.
5. **MVC und Architektur-Prinzipien von selbst** — klar trennen, wer was macht (Model / View / Control bzw. Daten, Oberfläche, Orchestrierung). Der Nutzer erwartet, dass der Agent das **ohne explizite Vorgabe erkennt und einhält**, nicht dass er es jedes Mal vorschreiben muss. *(BA, Call, Abgleich)*
6. **Arbeitsteilung** — Nutzer liefert die Struktur; Agent räumt auf, prüft und härtet nach. *(BA)*
7. **Zielbild: schmales Skript** — Seedance starten → Ton holen → zusammenschneiden; nur Videofunktion behalten; Ballast-Architektur weg, ohne Video-Erzeugung zu opfern. *(BA, Call)*
8. **Keine Woche mehr vergeuden** — Wut auf schlechte Architektur; Stopp Blind-Fixes ohne Vertrag. *(BA, Call)*
9. **`docs/pre-implementation.md` = verbindliche Checkliste vor Umsetzung** — nicht nur Hintergrundinfo. Provenance je Datei, Freigaben an konkreten Stand, ehrliche Audio-Spuren, kurz→lang per Stream-Copy, Worker für Higgsfield, Loop-eigene Entscheidungen (z. B. Thumbnail textfrei) markieren; Abnahme = Job-ID + freigegebene Vorschau + 1080p-Seam + `out/`. Vor dem nächsten großen Implementierungsschritt gegen diese Liste prüfen. *(Call, Abgleich)*
10. **Sanji-Formel nur als Orientierung / Info** — Nische → Szene → Seedance-Loop Start=Ende → Ton-Stack → Thumbnail → Langschnitt → Verpackung/Upload ist hilfreicher Kontext (`chapters-14`, YouTube-Video). **Kein Bauplan und keine Vertragsquelle.** Spezifikationen entstehen aus Loop-Verträgen und `pre-implementation.md`, nicht aus dem Transkript. *(Call, Abgleich)*
11. **Dynamik ohne Vertrag ist kein Fortschritt** — hart→dynamisch (Wizard-Config usw.) hat Fehler vermehrt; Umbauten brauchen zuerst Vertrag/Grundgerüst (siehe #4 und Bug #13). *(Call, Abgleich)*
12. **Nacht-Durchlauf ohne Rückfragen** — Nutzer hat freigegeben, priorisierte Aufgaben der Nacht ohne weitere Bestätigung abzuarbeiten (solange Scope der jeweiligen Aufgabe eingehalten wird). *(Call)*

---

## 3) Aufgaben (nummeriert, Priorität wie vom Nutzer gesetzt)

Priorität laut Nutzer-Schwerpunkten: Job-Progress-Sektionen → Live Log → Restzeit-Timer → Finalize hart → Thumbnail/Fremdbild → übrige Punkte.

1. Job-Progress-Payload um Sektionsfelder (Warteschlange, Upload, Metadaten, …) statt einer Zahl erweitern — `pipeline/api.py`. *(TL, BA, Call)* · **erledigt (Basis)**
2. Pro Sektion eigene Prozentzahl inkl. Dezimalstellen schreiben — `pipeline/api.py`. *(TL, JP)* · **erledigt (Basis)**
3. Pro Sektion Zeitschätzung (ETA / vergangen / Gesamt) schreiben — `pipeline/api.py`. *(TL, Call)* · **teilweise** (Job-ETA/Restzeit; Sektions-ETA noch dünn)
4. UI: pro Sektion Prozent + Zeit rendern — `web/src/App.tsx`. *(TL)* · **teilweise** (Prozent + Restzeit; Sektions-Zeit offen)
5. Full-Job: Warteschlangen-Anteil instrumentieren — `pipeline/api.py`. *(TL)*
6. Upload-Anteil instrumentieren — `pipeline/api.py` / `pipeline/youtube_upload.py`. *(TL)*
7. Metadaten-Anteil instrumentieren — `pipeline/api.py` / `pipeline/publish/youtube_metadata.py`. *(TL)*
8. Bei langen Jobs 2–4 Unterschritt-Zeilen parallel zur Prozentzahl — `pipeline/api.py` + `web/src/App.tsx`. *(TL, JP)*
9. Live-Log-Eintrag mit Funktions-/Schrittnamen — `pipeline/api.py`. *(TL, BA)* · **erledigt**
10. Live-Log-Eintrag mit Status Erfolg / Warnung / Error — `pipeline/api.py`. *(TL, Call)* · **erledigt**
11. Live-Log-UI: Funktion + Status sichtbar statt nur „läuft“ — `web/src/App.tsx` / `web/src/chrome/ActivityLog.tsx`. *(TL)* · **erledigt**
12. „Minute X von Y“ auf gemessene Laufzeit/ETA umstellen — `pipeline/api.py`. *(TL, BA)* · **erledigt**
13. UI-Restzeit aus Timestamps/ETA, nicht aus festem Label — `web/src/App.tsx`. *(TL)* · **erledigt**
14. Vor Finalize `HIGGSFIELD_ALLOW_HTTP` + API-Key prüfen, sonst hart fail — `pipeline/higgsfield.py`. *(TL, Call)* · **erledigt**
15. Stillen FFmpeg-Upscale-Fallback nur bei explizitem Opt-in — `pipeline/higgsfield.py` / `pipeline/assemble.py`. *(TL)* · **teilweise** (HTTP/Key-Pfad hart; Opt-in `local_ffmpeg_1080p` bleibt)
16. Finalize-Fehler klar an Job/UI, nicht als „Langvideo ok“ — `pipeline/api.py` / `pipeline/assemble.py`. *(TL)*
17. Szenen-Varianten ohne themenfremde Motive / bessere Prompt-Qualität — `pipeline/higgsfield.py` / `pipeline/prompt_builder.py`. *(TL, BA)*
18. Clip-Motion vs. Übergänge abstimmen — `pipeline/prompt_builder.py` / `pipeline/assemble.py`. *(TL, BA)*
19. ~~Original-Sanji-Transkript als verbindliche Grundlage ablegen~~ — **gestrichen / umformuliert:** Transkript höchstens als Info-Artefakt dokumentieren; **kein** verbindlicher Bauplan. Verträge unabhängig halten. *(Call, Abgleich)*
20. Architektur-Schnitt (Verträge + Grundgerüst) **vor** weiterem Feature-Code — Nutzer liefert Struktur; Agent härtet; MVC von selbst. *(BA, Call)*
21. Publish-Status in der UI verständlich machen (klar: wartend / freigeben / läuft / fertig / Fehler). *(Call, Abgleich)*
22. „1080p Clip ändern“ erklären oder Label/Flow so umbauen, dass Wirkung und Voraussetzung sichtbar sind. *(Call, Abgleich)*
23. Gegen `docs/pre-implementation.md` checken, bevor der nächste große Pipeline-Schritt gebaut wird. *(Call, Abgleich)*

---

## 4) Referenzen (kein Auftrag)

- **vidIQ** — externe Beobachtung: vidIQ konnte ein Thumbnail erzeugen, als Loop keins lieferte. Dient als **Qualitäts-/Existenz-Referenz** („so etwas braucht der Run“), **nicht** als Aufgabe, vidIQ zu integrieren oder zu steuern. *(Call, Abgleich)*
- **Sanji-YouTube-Video / Transkript** — Markt-/Workflow-Info (Schlafvideo-Formel). Orientierung ja, Spezifikation nein. *(Call, Abgleich)*
- **Medienordnung** — gesucht, **nicht gefunden** (kein Repo-/Notiz-Treffer). *(Call)*

---

## Kontext-Runs (Call)

- `beruhigender-schlaf-20261217-192517` — Cooler Night / Seedance / Approve-Fix / Thumbnail+Fremdbild
- `ambient-sleep-20261217-214057` — Langvideo full completed; Finalize-HTTP-Hinweis (danach hart fail spezifiziert)

## Verwandte Notiz-Dateien (nicht gelöscht)

- `session-2026-12-17-bugs-and-architecture.md`
- `job-progress-decimals-note.md`
- `session-2026-12-17-pipeline-task-list.md`
- `approve-lauf-vertrag.md`
- **diese Datei:** `session-2026-12-17-konsolidiert.md`

---

## Nachtrag 18.12.2026 � Tagesarbeit

Siehe docs/session/day-2026-12-18-plan.md. Kurz: pre-implementation Check, Split-Vertrag, job_progress.py aus pi.py, Higgsfield-L�cken (Soul/MCP, Finalize-Key). Nano Banana nicht einbauen.

### 18.12. Prompt-Sprachdateien
pipeline/prompts/de.json + en.json; Loader in pipeline/prompts/; siehe prompts-sprachen-2026-12-18.md.

