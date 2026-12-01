# Nachtloop UI

Interaktive 7-Stufen-Produktion für KI-Schlafvideos.

1. Thema & Look  
2. Recherche  
3. Szene wählen  
4. Audio Ja/Nein  
5. Vorschau + QC  
6. Full 1080p  
7. Ausgabeordner  

Die UI spricht die FastAPI unter `pipeline/api.py` an, die wiederum die bestehende CLI/FFmpeg-Pipeline nutzt. Kein Publish.

```bash
# from repo root
nachtloop-api
cd web && npm run dev
```

Öffnen: http://127.0.0.1:4317
