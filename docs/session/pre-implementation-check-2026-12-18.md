# pre-implementation.md — Check 18.12.2026

Gegen `docs/pre-implementation.md`. Kurz: Ist / Lücke / nächster Schritt.

| # | Vorschrift | Ist (18.12.) | Urteil |
|---|------------|--------------|--------|
| 1 | Provenance je Datei | `manifest.provenance[]` + `meta/provenance.json` vorhanden | **ok** |
| 2 | Freigabe an konkreten Stand | `manifest.approvals[]`, Binding in continue/full | **ok** (weiter hart halten) |
| 3 | Geräusche / Spuren ehrlich | `clip_gain_db`, `mix_mode` clip\|stems; Seedance = eine Spur | **ok** (Grenze dokumentiert) |
| 4 | kurz→lang Stream-Copy | `concat_stream_copy` + separater Audio-Bed in assemble | **ok** |
| 5 | Worker Higgsfield (HTTP) | MCP-first läuft; Open HTTP **aus** (`ALLOW_HTTP=0`, kein Key) | **Lücke** — Finalize/HTTP-Wallet |
| 6 | Eigene Decisions markieren | Thumbnail textfrei, LUFS −16, True-Peak in Theme/decisions | **ok** |
| Abnahme | Job-ID + Vorschau + 1080p-Seam + `out/` | Draft/Seam-Pfade da; natives 1080p ohne Key **nicht** belegt | **offen** bis Key/Credits |

**Fazit:** Vor großem Feature-Code keine neuen Direkt-Integrationen. Nächster Baustein = Architektur-Split + ehrliche Higgsfield-Config, nicht Nano-Banana-Zwang.
