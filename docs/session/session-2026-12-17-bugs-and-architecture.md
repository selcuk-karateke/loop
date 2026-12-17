# Sitzung 17.12.2026 (Abend) — Bugs + Architektur (vom Nutzer)

Quelle: Nutzeraussagen in dieser Session. Zum Merken / späteren Aufräumen. Keine Sofort-Umsetzung außer bereits erledigter Fixes.

## Gefundene Bugs / kaputte Verhaltensweisen

1. **Job Progress bei ~45 % stecken** — Anzeige zeigt vielerorts 45 %, auch wenn Schritte fertig sind; bei 88/89 % bleibt sie minutenlang stehen ohne echte Unterschritte.
2. **Restzeit / „Minute X von Y“ ist kein Timer** — fester Label-Wert statt echter Restzeit (Beispiel: „Minute 2 von 2“ lief über ~8 Minuten).
3. **Live Log nur „läuft“** — wenig Aussagekraft; welche Pipeline-Stufe wirklich aktiv ist, fehlt.
4. **Approve-Pfad ohne Clip-Audio-Extraktion** — `_extract_clip_audio_if_present` fehlte im Approve-Zweig → `Missing raw assets` / `sfx_clip.wav`. **Status: gefixt** (Extraktion in `_approve_audio_draft_sync` gehängt).
5. **Prozentanzeige zu grob** — braucht Dezimalstellen (z. B. 88,4 %) und bei langen Jobs (Langvideo-Mix) 2–4 Unterschritt-Zeilen.
6. **Szenen-Bilder qualitativ schwach** — die drei generierten Optionen sehen schlecht aus (Prompt-/Generierungsqualität).
7. **Animation/Zoom passt nicht zu Übergängen** — Clip-Motion und Seam/Übergänge stimmen nicht zusammen.
8. **Job Progress braucht Sektions-Prozente** — nicht eine einzige Zahl; pro Sektion (Warteschlange, Upload, Metadaten, …) eigene Prozentzahlen **und** Zeitschätzungen.
9. **Live Log muss konkret sein** — aufgerufene Funktion, Erfolg, Warnungen und Errors direkt anzeigen (nicht nur „läuft“).

### Weitere in derselben Session behandelte Brüche (Kontext)

- Seedance reclaimte alte MCP-Inbox (`allow_inbox_claim`) statt der gewählten Szene — Fix: `allow_inbox_claim=False`.
- Cooler Night erzwang Regen am Glas im Varianten-Lead — Lead entschärft.
- „minimaler Push-in“ in `CREATOR_SYSTEM_RULES` — aus den Creator-Regeln entfernt (Seedance-Template unverändert).
- Finalize nach Langvideo: `Finalize braucht HIGGSFIELD_ALLOW_HTTP=1 und HIGGSFIELD_API_KEY` (`finalize_seedance_draft`) → Fallback FFmpeg-Upscale; Full-Job trotzdem completed.

## Architektur-Aussagen des Nutzers (verbindlich für spätere Arbeit)

1. **`api.py` und `assemble.py` unter 200 Zeilen** — jeder Pipeline-Schritt eine eigene Datei.
2. **Prompts aus dem Code in eigene Sprachdateien** — eine Datei pro Sprache; neue Texte, nicht nur Ordner umbenennen.
3. **Jeder Schritt einzeln testbar** — feste Verträge zwischen Stufen; Lauf **bricht bei jedem Fehler ab**, kein stilles Weiterlaufen.
4. **Arbeitsteilung:** Nutzer liefert die Struktur; Agent räumt auf, prüft und härtet nach.
5. **Zielbild:** schmales Skript — Seedance starten → Ton holen → zusammenschneiden; **nur die Videofunktion behalten**; kaputte Architektur drumherum entfernen, ohne die Video-Erzeugung zu opfern.
6. **Haltung:** Wut auf die schlechte Architektur; keine weitere Woche vergeuden.
7. **Strukturänderung hart→dynamisch hat nicht geheilt** — bestehende Fehler blieben / neue kamen dazu. Alte Version: Videogenerierung mit Auflösungsproblemen, aber **weniger Fehler insgesamt**.
8. **Verträge entstehen nicht durch Nachbessern** — zuerst die Initialaufgabe definieren (was funktionieren muss), dann bestehendes Verhalten als Vertrag zwischen Abläufen nehmen, **Grundgerüst bauen, bevor irgendetwas programmiert wird**.
9. **MVC-Prinzip** — klar trennen, wer was macht. Der Nutzer erwartet, dass der Agent das **von selbst erkennt**, nicht dass er es vorschreibt.

## Aktiver Langvideo-Kontext (Stand beim Merken)

- Run: `ambient-sleep-20261217-214057` (nicht nur `beruhigender-schlaf-…`)
- Job `full` completed (~100 %, ~14 Min); Finalize-HTTP fehlte → Upscale-Hinweis in Notes/`loop_1080p.json`.

## Dateien dieser Notizen

- `session-2026-12-17-bugs-and-architecture.md` (diese Datei)
- `job-progress-decimals-note.md` (früherer Kurzvermerk Dezimalstellen/Unterschritte)
