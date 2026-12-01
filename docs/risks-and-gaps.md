# Zehn Gründe, warum das scheitern kann

1. **Kein nahtloser Loop** — Seedance/ähnliche Modelle erzeugen oft keinen echten Closed-Loop; xfade kaschiert nur.
2. **Near-static Frames** — Sleep-Szenen bewegen sich wenig; Auto-QC mit `freezedetect` false-positivert oder übersieht harte Cuts.
3. **Credit-Verbrennungen** — Jede Regenerierung kostet; ohne strikte Rohdatei-Wiederverwendung wird der Ultra-Saldo schnell leer.
4. **Epidemic-Download-Allowance** — Jeder Track/jede Regeneration braucht einen neuen Download; Links und Files dürfen nicht zwischen Videos wiederverwendet werden.
5. **YouTube-Recherche fragil** — HTML-Scraping bricht ohne API; Produktion muss (und tut) ohne Recherche weiterlaufen.
6. **1080p-Stundenlänge** — Stundenlanges Concat aus 5s-Clips ist speicher-/CPU-intensiv; Seam-Artefakte summieren sich.
7. **Audio-Phasen / Klicks** — Harte Loop-Punkte in SFX ohne Crossfade erzeugen hörbare Clicks trotz Loudnorm.
8. **MCP ≠ API** — Der Startbefehl kann lokal assemblieren, aber Generierung hängt am Agenten/MCP; unbeaufsichtigte Cron-Jobs brauchen später die offizielle API.
9. **Copyright / Platform Policy** — Epidemic-Lizenz gilt pro Video; YouTube Content-ID und KI-Labeling bleiben manuelle Risiken.
10. **Thema driftet** — Freie Topics ohne Theme-Tuning liefern inkonsistente Bildsprache (Regen/Jazz/Fantasy brauchen eigene Prompts).

# Zehn Dinge, die leicht vergessen werden

1. **Rohdateien nie neu generieren**, wenn `raw/` schon voll ist.
2. **Fortsetzungsbefehl nur nach Freigabe** (`continue --yes`) — Preview und Full teilen dieselben Assets.
3. **Preview muss den Übergang ≥2× zeigen** (hier: 3 Repeats / 2 xfade-Seams).
4. **Kein Auto-Publish** — `out/` ist nur Ablage.
5. **Thumbnail ohne Text-Overlay** (Text kommt in YouTube-Titel).
6. **Lautheit normalisieren** (Ziel ca. −16 LUFS) und True Peak begrenzen.
7. **Job-IDs und Prompts in `meta/` speichern** für Reproduzierbarkeit und Credits-Audit.
8. **SFX-Gains trennen** (Regen leiser als Kamin) — sonst Maskierung oder matschiger Mix.
9. **Projekt Zero nicht hineinzwingen** — anderes Produkt (Social/Spotify); nur Ideen klauen.
10. **Rechtliches / KI-Kennzeichnung** und stabile Upload-Metadaten (Titel, Beschreibung, Tags) vor dem manuellen Upload.

# Projekt Zero & bestehende Repos

## Projekt Zero (`selcuk-karateke/project-zero`)
- Next.js-14 Content-Pipeline (Spotify/OpenAI/Instagram) — **kein** Ambient-Sleep-Loop-Workflow.
- **Nahtlos integrieren? Nein.** Anderer Output (Cards/Posts vs. stündliche Loops), anderer Runtime-Stack.
- **Sinnvoll:** Ideen klauen — Draft→Export-Packaging, Credential-Trennung, wiederholbare „ein Befehl“-Stages. Nicht von null in Zero neu bauen.

## Bereits vorhandene Repos (GitHub, Owner)
| Repo | Relevanz |
|------|----------|
| `youtube-bgm-pipeline` / `youtube-bgm-auto` | BGM/YouTube-Automation — Closest prior art für Packaging/Upload-Prep |
| `RBMN-Looping-video` | Looping-Video-Erfahrung |
| `sleep-learning-engine` | Sleep-Thema, anderer Fokus (Lernen) |

**Empfehlung:** Dieses Repo bleibt die Sleep-Loop-Produktion (Higgsfield + FFmpeg). Packaging-/Upload-Ideen aus den BGM-Repos übernehmen, Zero nicht als Host missbrauchen.
