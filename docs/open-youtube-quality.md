# YouTube-Upload-Qualität — Stand & offene Punkte

Stand: 2026-12-02 (Europe/Berlin). Erste Mängel aus Nutzer-Feedback; App-Seite ist nachgezogen.

## Erledigt in der App

1. **Upload-Quelle** — `resolve_publish_video` bevorzugt Langvideo/`full_*.mp4` und `final_loop_1080p`; Draft/Preview nur mit `allow_low_quality` (UI-Checkbox). Prepare zeigt Qualität + Warnungen.
2. **Metadaten** — Titel/Beschreibung/Tags editierbar in Schritt 7; Defaults aus `out/title.txt`, `out/description.txt`, Theme-Tags; Beschreibung ohne Loop-interne Download-Hinweise (`clean_youtube_description`); Kategorie `10`, Sprache `de`.
   SEO-Autofix im Prepare/Publish-Pfad (`pipeline/publish/youtube_metadata.py`): Titel soft kürzen (Calm/Topic-Keywords behalten), Keywords in den ersten ~200 Zeichen der Beschreibung, Kapitel-Timestamps, ≥10 Tags; Thumbnail-Prompt-Hints (enger Ausschnitt, ruhigere Farben, klares Fokus).
3. **Thumbnail-Pfad** — `resolve_thumbnail` → JPEG 1280×720 via FFmpeg wenn möglich → `thumbnails.set`; UI zeigt Vorschau und nach Upload `thumbnail_set` / `thumbnail_error`.
4. **Fehler** — Google 403 Testing / 5xx / Quota mit freundlichen Meldungen; Job-Polling verträgt kurze „Failed to fetch“-Blips (bis 8 Retries).
5. **UI** — Panel immer in Schritt 7: OAuth-Status, Video-/Thumb-Vorschau, Metadaten-Felder, Sichtbarkeit, Publish-Ergebnis inkl. Studio-Link.

## Offen / abhängig von YouTube / Kanal

| Punkt | Warum offen | Was du tun kannst |
|-------|-------------|-------------------|
| Custom-Thumbnail sichtbar auf YouTube | Kanal muss für individuelle Vorschaubilder freigeschaltet sein (Telefonverifizierung in YouTube Studio). API-Fehler landet in `thumbnail_error`. | Studio → Einstellungen / Verifizierung prüfen; Upload erneut; Fehlertext in UI lesen |
| Encoding/Bitrate „wie Streamer“ | Wir laden die erzeugte 1080p-Datei hoch; YouTube re-encodet. Schlechte Quelle = schlechter Look. | Final-Loop/Langvideo in Schritt 6 erzeugen; Draft nicht mit Checkbox erzwingen |
| OAuth Testing 403 | Google erlaubt nur eingetragene Testnutzer | Cloud Console → OAuth consent → Test users |
| Google Console HTTP 500 | Google-Seite, nicht Loop | Später erneut; Upload über die App bleibt unabhängig |

## Akzeptanz-Check

- [x] UI: Metadaten editieren, Vorschau, Status, klare Fehler
- [x] Kein stiller Draft-Upload ohne Opt-in
- [x] Thumbnail wird versucht und Fehler gemeldet
- [ ] Custom-Thumb auf dem Kanal sichtbar — **Kanal-Voraussetzung**
- [ ] Subjektive Bildqualität — hängt vom Render in Schritt 6 ab
