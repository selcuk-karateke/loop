# Offen: YouTube-Upload-Qualität (Stand 2026-12-02, Europe/Berlin)

Nutzer-Feedback: Upload **technisch erfolgreich**, Ergebnis **inakzeptabel**. Morgen hier anknüpfen.

## Mängel

1. **Fehlendes Titelbild / Thumbnail** — nach `videos.insert` kein brauchbares Custom-Thumbnail auf YouTube (prüfen: `thumbnails.set` mit `out/thumbnail.png` / gewählter Variante; Scope/Fehler/Quota).
2. **Unvollständige Metadaten** — Titel, Beschreibung, Tags, Kategorie (und ggf. Sprache/Lizenz) vor Upload prüfen und vollständig aus dem Paket (`out/title.txt`, `out/description.txt`, Theme-Tags) setzen.
3. **Schlechte Videoqualität** — Upload-Quelle prüfen: bevorzugt Langvideo/`full_*_1080p.mp4` bzw. `final_loop_1080p`, nicht Draft/Sample; Encoding/Bitrate/Auflösung im Publish-Pfad nachziehen.

## Kontext

- Flow: Schritt 7 → OAuth → `POST /api/runs/{id}/youtube/publish`
- Code: `pipeline/youtube_upload.py` (`upload_video_file`, `resolve_publish_video`)
- Thumbnail-Pfad wird bereits optional übergeben — Fehler vermutlich still (`thumbnail_set` / `thumbnail_error` auswerten und in UI zeigen)

## Akzeptanz morgen

- Custom-Thumbnail sichtbar auf YouTube
- Titel/Beschreibung/Tags wie in Schritt 7
- Hochgeladenes Video in akzeptabler 1080p-Qualität (nicht Draft/Sample)
