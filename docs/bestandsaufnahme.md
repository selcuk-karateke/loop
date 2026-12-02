# Bestandsaufnahme — Loop (Stand 2026-12-02)

Brutal ehrlich: was **wirklich** gebaut ist, was nur geplant/doku-behauptet ist, und wo Widersprüche liegen. Keine Secrets, keine Beschönigung.

---

## 0. Kurzfazit

- Es gibt eine **7-Schritt-Web-App** (`web/`, Vite :4317) und ein **FastAPI-Backend** (`pipeline/api.py`, `loop-api` :8787) plus CLI (`sleep-video`).
- **Higgsfield-HTTP-Worker existiert** (`pipeline/higgsfield.py`, CLI `generate`, API `POST …/generate`) — aber die **App ruft `generateHiggsfield` nirgends auf**. Schritt „Szenen generieren“ kopiert **Sample-/Bundled-Stills**, markiert als `is_sample`.
- **Belastbarer End-to-End-Lauf mit bezahltem Higgsfield-Job + freigegebener 1080p-Vorschau + vollem Export** ist laut Docs **noch nicht als Abnahme belegt** (historisch: API-Wallet `403 not_enough_credits`; MCP-Credits ≠ API-Wallet).
- Creator-/Transkript-Regeln sind **teilweise** in Prompts und Docs, **nicht** vollständig in Recherche/Monetarisierung/Trends.

---

## 1. Die App (`web/`)

### 1.1 Stack / Einstieg

| Was | Ist |
|-----|-----|
| Framework | React + TypeScript + Vite + Tailwind |
| Einstieg | `web/src/main.tsx` → `App.tsx` |
| API-Client | `web/src/api.ts` (`VITE_API_BASE` optional, sonst relative `/api/…` via Proxy) |
| Ports (lokal) | UI **4317**, API **8787** |
| Globale UI | Statusleiste Zugänge (`GET /api/access` / health.access), Stepper 1–7, Fehlerbanner, Busy-State |

### 1.2 Die sieben Schritte

#### Schritt 1 — Thema & Look

| Aspekt | Inhalt |
|--------|--------|
| **UI** | Button „Beispiele per KI neu“; Themen-Chips (category · topic); Input Thema; Look-Chips (nach Themenwahl); Textarea Look; Zahl Ziellänge Minuten (Default aus health, sonst 180); Button „Run starten“ |
| **Endpunkte** | `GET /api/health` (Start); `GET /api/access`; `POST /api/examples/generate`; `POST /api/examples/looks` (bei Chip/Blur); `POST /api/runs` (start, `skip_research: false`); `GET /api/runs/latest/preferred` (letzter Run) |
| **Dynamisch** | OpenRouter-Beispiele + Look-Varianten, wenn Key gesetzt; sonst Fallback-Listen |
| **Hardcoded** | Kategorien-Erwartung Schlaf/Affirmation/Ambient/Lofi/Natur (LLM-Prompt); UI-Texte; Minuten min/max 1–600; Default finalize später im Backend `local_ffmpeg_1080p` |
| **Nebenwirkung** | `POST /api/runs` führt **sofort YouTube-Recherche** aus (nicht erst „wenn Nutzer Schritt 2 drückt“) |

#### Schritt 2 — Recherche

| Aspekt | Inhalt |
|--------|--------|
| **UI** | Quelle/Label; Fehlertext; Button „Recherche aktualisieren“; Liste Titel + Kanal + Upload + Aufrufe; Weiter zu Szenen (ohne Pflicht-Treffer) |
| **Endpunkte** | `POST /api/runs/{id}/research` (Refresh); Daten kommen oft schon aus `create_run` |
| **Dynamisch** | Treffer aus YouTube Data API oder HTML-Scrape |
| **Hardcoded / fehlt** | Keine Filter-UI (Aufrufe, Datum, Kanalgröße); keine Mehrfach-Suchbegriffe; kein vidIQ/Trends; Query = **nur Thema** (seit Fix) |

#### Schritt 3 — Szene wählen

| Aspekt | Inhalt |
|--------|--------|
| **UI** | Drei Prompt-Textareas (scene / seedance / thumbnail); „Optionen generieren“; 2–3 Szenen-Karten (Bild + Label); Weiter nur wenn `scene_selected` |
| **Endpunkte** | `PUT /api/runs/{id}/prompts` (onBlur); `POST …/scenes/generate`; `POST …/scenes/select` |
| **Dynamisch** | Prompt-Texte aus `prompt_builder` / Meta-Dateien; editierbar |
| **Hardcoded / Lücke** | „Optionen generieren“ → **`_seed_options`**: kopiert dieselbe Still-Datei dreimal, Labels „Warm Amber / Cooler Night / Closer Fire“, **`sample: true`**. **Kein Aufruf von `api.generateHiggsfield` in `App.tsx`.** Labels nennen `soul_cinematic`, aber die UI löst keinen Higgsfield-Submit aus. |

#### Schritt 4 — Audio prüfen

| Aspekt | Inhalt |
|--------|--------|
| **UI** | „Audio laden“; Liste Spuren (clip oder separate Beds + Musik); Slider Musik-Gain; Slider Clip-Gesamtgain wenn `audio_source=clip`; Ja/Nein |
| **Endpunkte** | `POST …/audio/generate`; `POST …/audio/gain`; `POST …/audio/clip-gain`; `POST …/audio/approve` |
| **Dynamisch** | Extrahierte Seedance-Tonspur `sfx_clip.wav` wenn vorhanden; sonst Sample-Beds; `music_gen` WAV |
| **Hardcoded** | Gain-Defaults (Musik ~−18, Clip ~−3); bei Approve wird Draft im Backend mitgebaut |

#### Schritt 5 — 30s-Draft

| Aspekt | Inhalt |
|--------|--------|
| **UI** | Generatoren-Zeile; „30s-Draft erneut rendern“; Video Seam-Check; optional Musik-Seam-Audio; QC-Stats; Ja/Nein Freigabe |
| **Endpunkte** | `POST …/draft` (auch `preview`-Alias); `POST …/preview/approve` |
| **Dynamisch** | FFmpeg-Assemble aus `raw/` |
| **Lücke** | Ohne echten Seedance-Loop oft nur bundled `preview.mp4` / Sample — Run bleibt `is_sample_run` |

#### Schritt 6 — Final-Loop & Langvideo

| Aspekt | Inhalt |
|--------|--------|
| **UI** | Final-Loop 1080p rendern; Seam-Video; Ja/Nein; dann „Langvideo starten“ + Job-Polling |
| **Endpunkte** | `POST …/final-loop`; `POST …/final-loop/approve`; `POST …/full`; `GET /api/jobs/{id}` |
| **Dynamisch** | Default-Modus `local_ffmpeg_1080p`; Theme/`wizard.finalize_mode` kann `higgsfield_same_draft` sein |
| **Lücke** | HTTP-Finalize nur wenn Draft-`request_id` und Credits; App steuert Finalize-Modus kaum sichtbar |

#### Schritt 7 — Ausgabe

| Aspekt | Inhalt |
|--------|--------|
| **UI** | 3 Thumbnail-Varianten wählen; Testlauf-Export-Freigabe wenn Sample; Output laden; Titel/Beschreibung/Dateien-Liste |
| **Endpunkte** | `POST …/thumbnails/select`; `POST …/export/allow-sample`; `GET …/output` |
| **Dynamisch** | Dateien unter `out/`; Thumbnails meist Kopien des Scene-Stills (`is_sample`) |
| **Hardcoded** | Kein YouTube-Upload; Titel/Beschreibung aus Theme-Templates, **nicht** OpenRouter |

### 1.3 `api.ts` — Client vorhanden, UI ungenutzt

| Client-Methode | Route | In `App.tsx` genutzt? |
|----------------|-------|------------------------|
| `generateHiggsfield` | `POST /api/runs/{id}/generate` | **Nein** |
| `preview` | `POST …/preview` | Nein (nur `draft`) |
| Rest (runs, research, scenes, audio, draft, full, …) | diverse | Ja |

### 1.4 Hardcoded vs. dynamisch (App-übergreifend)

| Hardcoded | Dynamisch |
|-----------|-----------|
| 7 Stage-Titel | Run-Payload / Manifest |
| Fallback-Beispiele in Backend wenn kein OpenRouter | OpenRouter-Beispiele/Looks |
| Sample-Szenen-Labels | Prompt-Texte nach Topic/Look |
| Default Gains, Minuten | Wizard-State, QC, Job-Status |
| Kein Auth in der App | Access-Status nur „Key gesetzt?“ |

---

## 2. Die Pipeline (`pipeline/`)

### 2.1 Modulübersicht

| Datei | Rolle |
|-------|--------|
| `api.py` | FastAPI: Runs, Wizard, Jobs, Examples, Media |
| `cli.py` | `sleep-video doctor/start/generate/preview/continue` |
| `research.py` | YouTube Data API v3 + HTML-Fallback |
| `prompt_builder.py` | Drei Vorlagen + Creator-Regeln → `meta/*.txt` |
| `llm.py` | OpenRouter Chat; Beispiele + Look-Varianten + optionale Slot-Verfeinerung |
| `higgsfield.py` | MCP-first, HTTP-Fallback; Soul + Seedance Draft/Finalize |
| `assemble.py` | Draft 30s, Final-Loop, Full, Plan, Asset-Discovery |
| `ffmpeg_ops.py` | Mix, Loudnorm, xfade, extract, QC, stream-copy |
| `music_gen.py` | lavfi `aevalsrc` + `afade` → ~180s WAV |
| `manifest.py` | Run-Dirs, Theme laden, Package-Copy |
| `models.py` | Theme/Run/Job-Typen, Decisions |
| `provenance.py` | Per-Datei Provenance + Binding |
| `access.py` | `.env` laden, Access-Status ohne Secret-Werte |

### 2.2 `research.py`

- **Suchbegriff:** genau `topic.strip()` — **kein** Suffix mehr (`"youtube loop video"` entfernt).
- **API:** `GET youtube/v3/search?part=snippet&q=<topic>&type=video&maxResults=8` → dann `videos.list` für statistics (Views) + snippet (Upload, Kanal).
- **Filter:** keine (kein `order`, kein `publishedAfter`, kein Mindest-Views, keine Kanalgröße).
- **Bei Key + 403:** Fehler speichern, **kein** stilles HTML-Fallback.
- **Ohne Key:** HTML-Scrape, bis ~12 Titel, ohne Views/Kanal.
- **Persistenz:** `meta/research.json` (+ Manifest `research`).

### 2.3 `prompt_builder.py`

- **Vorlagen:** `SCENE_TEMPLATE`, `SEEDANCE_TEMPLATE`, `THUMBNAIL_TEMPLATE`.
- **Feste Creator-Regeln im Text** (u. a.): 16:9; Fensterregel warm innen/kalt außen; Ankerobjekt; keine Personen; Startbild=Endbild; Draft 480p `draft:true`; Seedance nur Umgebungston, Musik separat; Thumbnail ohne Text.
- **Slots:** Heuristik `_infer_slots` (+ optional LLM-Verfeinerung mit `CREATOR_SYSTEM_RULES`).
- **Ausgabe:** `meta/scene_prompt.txt`, `seedance_prompt.txt`, `thumbnail_prompt.txt`, `prompts.json`.
- **Theme-Fallback:** YAML-Prompts + `_ensure_creator_rules` hängt fehlende Phrasen an.

### 2.4 `higgsfield.py`

| Punkt | Ist |
|-------|-----|
| Transport | Default `HIGGSFIELD_TRANSPORT_ORDER=mcp,http` |
| MCP | Nur wenn Executor registriert oder Bridge; Python allein spricht MCP-Tools **nicht** zuverlässig → fällt auf HTTP |
| HTTP Auth | `Authorization: Key ID:SECRET` aus `HIGGSFIELD_API_KEY` / `HF_KEY` |
| Bild-Alias | `soul_cinematic` → `higgsfield-ai/soul/standard` |
| Video-Alias | `seedance_2_5` → `bytedance/seedance-2.5/image-to-video`, Mode **`omni_reference`**, Start=Ende, `draft:true` → 480p |
| Finalize | `bytedance/seedance-2.5/finalize-draft` |
| Wallets | MCP-Plan-Credits ≠ Open-API-USD (siehe cost-Doc) |

### 2.5 `assemble.py` / `ffmpeg_ops.py` / `music_gen.py`

- Draft ~30s aus Rohloop (xfade/Repeats), Seam-Check ≥2 Übergänge.
- Final-Unit 1080p einmal encoden; Langvideo bevorzugt Stream-Copy + separates Audio-Bed.
- Mix: Clip-Gesamtgain **oder** Stem-Gains; Musik lavfi; Loudnorm Ziel −16 LUFS / TP −1.5 (Theme).
- QC: freezedetect/silence — **diagnostisch**, kein Beweis für sauberen Loop.

### 2.6 `llm.py`

- Default-Modell: **`openai/gpt-4o-mini`** (`OPENROUTER_MODEL` override).
- Nutzung: Themen-Beispiele, Look-Varianten, optionale Prompt-Slots.
- **Nicht:** Thumbnail-Bild, Titel, Beschreibung, YouTube-Tags aus LLM.

### 2.7 `cli.py`

- `doctor`, `start`, `generate` (Higgsfield), `preview`, `continue --yes` (Binding prüfen, Full).
- CLI kann Higgsfield anstoßen; App-Wizard tut das **nicht** über denselben Button.

### 2.8 `api.py` — zentrale Ehrlichkeit

- `POST /scenes/generate` Kommentar/Notiz: Sample/local **until Higgsfield API key is bound** — implementiert aber **weiterhin `_seed_options`**, ohne automatischen HF-Call.
- `create_run` setzt anfangs **`is_sample_run=True`**.
- `POST /generate` existiert und ruft Worker auf — **UI verdrahtet es nicht**.

---

## 3. Modelle und Dienste

| Dienst | Modell/Verfahren | Wofür | Wer führt aus |
|--------|------------------|-------|----------------|
| Higgsfield MCP | Plan-Credits (z. B. Ultra) | Bild/Video wenn Agent-Executor | Nur mit registriertem MCP-Executor / Bridge |
| Higgsfield Open API | Soul Standard, Seedance 2.5, Finalize | Unbeaufsichtigte Jobs | Worker/CLI/API `/generate` |
| OpenRouter | `openai/gpt-4o-mini` | Text-Beispiele/Looks/Slots | Backend ja |
| music_gen | FFmpeg lavfi | Musik-Bed | Backend ja |
| FFmpeg | lokal | Alles Schnitt/Mix/QC/Export | Backend ja (Pflicht) |
| YouTube Data API v3 | search + videos | Recherche | Backend ja, optional |
| Epidemic Sound | — | **entfernt** aus Feature-Liste/Access | nicht integriert |
| vidIQ / Google Trends | — | Creator-Kapitel Nachfrage | **nicht integriert** |

### Kosten (aus `docs/cost-mcp-vs-api.md`, Kurz)

- MCP Draft-Pfad grob ~1+15 Credits; Finalize teuer (~80 Credits Quote).
- HTTP Draft grob ~$0.09+$0.59; Finalize ~$3+.
- **Getrennte Wallets** — volles Ultra füllt API-Key nicht.

### Widerspruch in `docs/models.md`

Die Tabelle „Backend führt aus? **Nein**“ für Higgsfield ist **veraltet**: Worker existiert. Gleichzeitig ist die **App-Hauptstrecke** faktisch noch Sample/FFmpeg ohne UI-Trigger für `/generate`. Beide Aussagen gleichzeitig zu lesen erzeugt Verwirrung — Ist-Zustand: **Worker ja, App-Wizard nutzt ihn nicht**.

---

## 4. `.env` / Zugänge

### 4.1 In `.env.example` / Access-Bar

| Variable | Pflicht? | Zweck |
|----------|----------|--------|
| `YOUTUBE_API_KEY` (Aliases: `YOUTUBE_DATA_API_KEY`, `GOOGLE_API_KEY`) | Optional | Recherche |
| `HIGGSFIELD_API_KEY` (Aliases: `HF_KEY`, intern auch `HF_API_KEY`/`HF_CREDENTIALS`) | Pflicht laut Access | Open HTTP API `ID:SECRET` |
| `OPENROUTER_API_KEY` | Optional | LLM-Beispiele |
| `OPENROUTER_MODEL` | Optional | Default gpt-4o-mini überschreiben |

### 4.2 Weitere Env (Code, nicht immer in `.env.example`)

| Variable | Zweck |
|----------|--------|
| `HIGGSFIELD_TRANSPORT_ORDER` | Default `mcp,http` |
| `HIGGSFIELD_MCP_BEARER` | Signal/Bridge (kein voller Tool-Client allein) |
| `SLEEP_VIDEO_FULL_MINUTES` | Default Full-Länge (API) |
| `LOOP_API_PORT` / `SCHLAFVIDEO_API_PORT` / `NACHTLOOP_API_PORT` | API-Port |
| `VITE_API_BASE` | Frontend-API-Prefix |

### 4.3 Epidemic

- **Nicht** in `.env.example`, **nicht** in `access.py`.
- README/Docs: bewusst entfernt; Ambient aus Seedance-Clip, Musik lokal.
- Nutzerfrage „Epidemic optional“: im **aktuellen Code nicht mehr als Access-Item** vorgesehen.

### 4.4 Sicherheitshinweis

- `.env` ist gitignored. Werte dürfen **nie** in Docs/Commits/Chats landen.
- Access-API liefert nur gesetzt/fehlt + Fehlermeldungen ohne Key.

---

## 5. Die Docs

| Datei | Inhalt | Lücke / Widerspruch |
|-------|--------|---------------------|
| `chapters-14.md` | Mapping 14 Kapitel → Pipeline-Stufen; Transkript **nicht** abgedruckt | Keine exakten Recherche-Filter/Suchvolumen; „Backend führt Higgsfield noch nicht selbst aus“ in Kap.5-Zeile **veraltet** vs. Worker |
| `models.md` | Modelle, Alias-Mapping, OpenRouter, music_gen | Tabelle „Backend führt aus? Nein“ vs. existierender Worker |
| `cost-mcp-vs-api.md` | MCP vs HTTP Preise/Wallets | — |
| `risks-and-gaps.md` | 10 Fail-Gründe + 10 Vergessene | Epidemic-Punkt angepasst; Recherche „fragil“ bleibt wahr |
| `pre-implementation.md` | Sechs Korrekturen + Abnahmekriterium | Abnahme (echter Job+1080p+Export) weiterhin als **offen** markiert (Stand Credits) |
| `README.md` | Funktionsliste, Start, Run-Layout | Behauptet App-Flow; verschweigt, dass UI `/generate` nicht aufruft |
| **Diese Datei** | Bestandsaufnahme | — |

---

## 6. Runs (`runs/<id>/`)

### 6.1 Typische Struktur

```
runs/<topic>-<timestamp>/
  raw/       # scene_still, scene_option_*, loop.mp4, sfx_*, music_bed.wav, thumb_variant_*
  preview/   # draft_30s, draft_seam_check, music_seam_check, final_loop*, final_unit*
  full/      # full_*min_1080p, beds
  meta/      # manifest, research, provenance, generation_plan, qc_*, prompts*, request_ids, higgsfield_* attempts
  out/       # MP4, thumbnail, title.txt, description.txt, tags.txt
```

### 6.2 Meta pro Run (was gespeichert wird)

| Artefakt | Inhalt |
|----------|--------|
| `manifest.json` | topic, look/wizard, Freigaben, Gains, Sample-Flags, research-Einbettung, Status |
| `research.json` | query, items (title/channel/views/uploaded), source, errors |
| `generation_plan.json` | geplante HF-Schritte/Parameter |
| `provenance.json` | per-Datei Prompt/Modell/Settings/Hashes/request_id |
| `scene_prompt.txt` / `seedance_prompt.txt` / `thumbnail_prompt.txt` | editierbare Prompt-Texte |
| `prompts.json` | Slots, source, Creator-Rules-Sidecar |
| `qc_*.json` | Draft/Final QC |
| `*_request_id.txt` | HF Job-IDs wenn Submit lief |
| `higgsfield_*.json` / `mcp_*` | Attempt-Logs (wo vorhanden) |

### 6.3 Vorhandene Beispiel-Runs (Repo)

- `regen-kamin-uebergangstest-*` — Übergangstest Sample/FFmpeg-Pfad
- `binding-streamcopy-test-*` — Binding/Stream-Copy
- `regen-kamin-20261202-002516` — HF/MCP Attempt-Artefakte (`scene_request_id`, submit retests)
- `regen-kamin-20261202-004222` — Prompt-Builder Meta (`scene/seedance/thumbnail_prompt.txt`)

---

## 7. Alle offenen Fragen, Ungereimtheiten, Widersprüche

1. **Original-Transkript** (*KI-Schlafvideos-Transkript-DE*) liegt **nicht** im Repo; `chapters-14.md` sagt das ausdrücklich. Regeln müssen aus Chat/Erinnerung rekonstruiert werden → Drift-Risiko.
2. **`chapters-14.md` ≠ vollständiger Creator-Prompt** — keine detaillierten Recherche-Regeln (Volumen, Konkurrenz, Saisonalität, kleine Kanäle, Abrufdatum-Zeitraum).
3. **Kapitel-Reihenfolge vs. App:** Transkript/Kapitel: erst Markt/Recherche (Kap.1), dann Nische/Thema (Kap.2). **App:** erst Thema/Look (Schritt 1), dann Recherche (Schritt 2). Zusätzlich startet Recherche schon bei `create_run`.
4. **Recherche unvollständig vs. Creator-Anspruch:** kein Suchvolumen, kein Zeitraum-Vergleich, keine Filter Aufrufe/Uploaddatum/Kanalgröße, keine „kleinen Kanäle“-Logik, kein vidIQ, kein Google Trends.
5. **Suchbegriff-Historie:** lange `{topic} youtube loop video` — **jetzt** nur Thema; alte `research.json` in Runs enthalten noch den Suffix.
6. **Look „wenig“:** Themen-Chips hatten Look nur als Begleitfeld; Look-Nachladen war fehlend → behoben (`/api/examples/looks`), aber Look-Chips brauchen laufenden Server mit neuer Route (404 bis Restart war real).
7. **Szenen „generieren“ ohne Higgsfield in der UI:** Sample-Kopien; `generateHiggsfield` tot im Client.
8. **`docs/models.md` / `chapters-14` veraltet** zu „Backend führt HF nicht aus“ vs. Worker vorhanden.
9. **MCP vs API Wallet:** Ultra-Credits sichtbar ≠ API-Key-Guthaben; Submit mit Key → historisch **`403 not_enough_credits`**.
10. **Abnahmekriterium offen:** Job-ID + freigegebene Preview + geprüfter 1080p-Seam + volles `out/` — Docs sagen noch nicht erfüllt.
11. **True Peak −1.5 / −16 LUFS / Thumbnail ohne Text:** bewusst **eigene** Loop-Entscheidungen; Creator oft Text im Thumbnail — Widerspruch dokumentiert, aber Nutzer können Creator-Treue erwarten.
12. **4000 Stunden Watchtime / Monetarisierung** aus Transkript: **nirgends** umgesetzt (kein Tracking, keine Schwellen, keine UI).
13. **Draft-Parameter im Prompt-Text:** Creator-Regeln stehen jetzt **im** Prompt (480p, Musik separat); Higgsfield-API braucht dieselben Felder **zusätzlich** als JSON-Parameter — Doppelung/Drift möglich wenn nur Text editiert wird.
14. **`is_sample_run=True` bei jedem neuen UI-Run** — Export gesperrt bis Testlauf-Freigabe, auch wenn später echte Assets kommen (Invalidierungslogik prüfen).
15. **Epidemic:** früher angedacht, jetzt entfernt — Docs/Access bereinigt; Theme `sfx.query` Strings sehen noch nach „Suchqueries“ aus, werden aber nicht gegen Epidemic aufgelöst.
16. **Titel/Beschreibung:** Theme-Templates, keine LLM-Qualitätssicherung; Tags minimal.
17. **OpenRouter-Slot-LLM** in `prompt_builder` kann Latenz/Kosten bei jedem Build verursachen (`use_llm_slots=True` Default).
18. **Kein Auth** auf API — lokal ok, Publish als öffentliche App riskant.
19. **Kapitel „kein Editor/keine Web-App“** in `chapters-14` „bewusst nicht gebaut“ widerspricht der **existierenden Web-App**.
20. **Repo-Umbenennung:** Origin meldet Move nach `selcuk-karateke-dev/loop`; lokaler Clone-Pfad kann noch Temp-Namen tragen.

---

## 8. Die sechs Korrekturen (umgesetzt)

Aus `docs/pre-implementation.md` — Status laut Code/Docs:

| # | Korrektur | Umsetzung |
|---|-----------|-----------|
| 1 | Rohdateien gezielt wiederverwenden + Provenance | `provenance.py`, `meta/provenance.json`, Manifest-Einträge |
| 2 | Freigabe an Preview-Stand binden (Hashes) | `approvals` + Binding-Check in `continue --yes` / `POST /full` |
| 3 | Geräusche: bei einer Spur nur Gesamtgain | `audio_source=clip` + `clip_gain_db`; Stems nur wenn getrennt |
| 4 | Kurzer 1080p-Unit, dann Stream-Copy; Audio separat | `assemble` Final-Unit + concat_stream_copy; Musik-Bed separat |
| 5 | Unbeaufsichtigte HF-Generierung (HTTP-Worker) | `higgsfield.py` + CLI `generate` + `POST /generate` — **UI fehlt** |
| 6 | Eigene Entscheidungen markieren | Thumbnail ohne Text; −16 LUFS; TP −1.5 in Theme/`decisions` |

---

## 9. Was der Nutzer in der Praxis heute bekommt

1. Thema/Look inkl. KI-Chips wählen → Run anlegen.
2. YouTube-Liste zum **reinen Thema** sehen (wenn API ok) — ohne Kapitel-Filter.
3. Prompts mit Creator-Regeln in Schritt 3 editieren.
4. „Szenen generieren“ → **Sample-Bilder**, keine automatische Soul-Generierung aus der App.
5. Audio/Draft/Final/Full über **FFmpeg** mit vorhandenen/bundled Rohdateien; Sample-Export-Gate.
6. Echten Higgsfield-Lauf nur über **CLI/`POST /generate`** (oder manuelles MCP), nicht über den Wizard-Hauptknopf.

---

## 10. Empfohlene nächste Klärungen (Fragen, keine Zusagen)

- Soll die App einen expliziten Button „Higgsfield generieren (Credits)“ in Schritt 3 bekommen?
- Sollen Recherche-Filter (Views/Datum/Kanalgröße) und Trends **verbindlich** nachgezogen werden — und woher stammen die exakten Schwellen, wenn das Transkript fehlt?
- Bleibt Thumbnail **ohne** Text (Loop-Entscheidung) oder Creator-Text-Overlay?
- Welches Wallet ist produktionsführend: MCP Ultra oder Open API Prepaid?

---

*Ende Bestandsaufnahme. Bei Konflikt zwischen Marketing-README und diesem Dokument gilt der Code + diese Liste.*
