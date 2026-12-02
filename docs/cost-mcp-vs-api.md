# Higgsfield: MCP vs Open HTTP-API — Kosten

Zwei **getrennte Produkte / Wallets** (offizielle Help-Center-Angaben):

| | **MCP** (Cursor / Agent) | **Open HTTP-API** |
|--|--------------------------|-------------------|
| Konto | higgsfield.ai Plan (z. B. Ultra) | Prepaid-USD-Balance + API-Key |
| Abrechnung | Plan-**Credits** | **USD** pro erfolgreicher Generation |
| Auth | OAuth (kein API-Key) | `Authorization: Key ID:SECRET` |
| Unlimited / Free Gens | Nein (MCP immer Credits) | entfällt |

Quellen: [What is Higgsfield MCP](https://higgsfield.ai/creator-hub/help-center/integrations/what-is-higgsfield-mcp), [What is the Higgsfield API](https://higgsfield.ai/creator-hub/help-center/integrations/what-is-the-higgsfield-api), [Open API pricing](https://open.higgsfield.ai/pricing), MCP `estimate_*_cost` (Live-Quotes).

## Loop-relevante Quotes (Regen/Kamin)

| Schritt | MCP (Credits) | HTTP-API (USD) |
|---------|---------------|----------------|
| Bild `soul_cinematic` / Soul Standard 720p | **1** Credit (Historie: 0,12 abgebucht) | **$0.094** (`credits` Feld API-Estimate: 1.5) |
| Bild Soul Standard 1080p | ~1–3 Credits je Quote | **$0.188** |
| Video `seedance_2_5` omni, **draft:true**, 5s | **15** Credits | **~$0.59** (480p × $0.1177/s × 5) |
| Video omni, **720p** ohne Draft, 5s | **35** Credits | **~$1.32** ($0.2647/s × 5) |
| Finalize Draft → 1080p, 5s | MCP-Quote **~80** Credits | **~$3.26** ($0.6518/s × 5) |

## Was ist günstiger?

Wenn das **Ultra-Abo bereits läuft** und Plan-Credits frei sind, ist **MCP effektiv günstiger** für denselben Draft-Lauf:

- MCP Vorschau (1 + 15) ≈ **16 Plan-Credits** → bei Ultra annual (~$0,03/Credit) ≈ **$0,48**
- HTTP Vorschau (Bild 720p + Draft) ≈ **$0,09 + $0,59 ≈ $0,68**

HTTP lohnt sich für **unbeaufsichtigte Produkt-Pipelines** ohne Agent/OAuth; MCP für **Agent-Läufe** gegen das Ultra-Wallet (~1600 Credits verfügbar).

**Wichtig:** MCP-Guthaben und API-Key-Wallet sind **nicht** austauschbar. Ein volles Ultra-Konto füllt den Open-API-Key nicht auf.
