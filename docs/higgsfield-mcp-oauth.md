# Higgsfield MCP OAuth (Plan-Credits Bearer)

Die Pipeline kann ihren eigenen MCP-Bearer holen — **ohne Cursor-Plugin**.

## Auth-Server (aus Metadata)

Quelle: `https://mcp.higgsfield.ai/.well-known/oauth-authorization-server`

| Endpoint | URL |
|----------|-----|
| Authorize | `https://mcp.higgsfield.ai/oauth2/authorize` |
| Token | `https://mcp.higgsfield.ai/oauth2/token` |
| Register (DCR) | `https://mcp.higgsfield.ai/oauth2/register` |
| Resource | `https://mcp.higgsfield.ai/mcp` |

Public Client + PKCE (`S256`), Scopes: `openid email offline_access`, Grant: `authorization_code` + `refresh_token`.

## Endpunkte (API :8787)

| Method | Path | Zweck |
|--------|------|--------|
| GET | `/api/higgsfield/oauth/status` | Status / client_id / expires |
| POST / GET | `/api/higgsfield/oauth/start` | Auth-URL (DCR + PKCE) |
| GET | `/api/higgsfield/oauth/callback` | Code → Token, schreibt Bearer |
| POST | `/api/higgsfield/oauth/refresh` | Refresh-Token tauschen |
| POST | `/api/higgsfield/oauth/disconnect` | Tokens löschen |

## CLI

```bash
# API muss laufen (Callback auf :8787)
uvicorn pipeline.api:app --host 127.0.0.1 --port 8787

python -m pipeline.cli higgsfield-oauth-start
# oder:
curl -X POST http://127.0.0.1:8787/api/higgsfield/oauth/start
# → auth_url im Browser öffnen
```

## Speicher

- `cache/higgsfield_mcp_oauth/client.json` — dynamisch registrierte `client_id`
- `cache/higgsfield_mcp_oauth/tokens.json` — access + refresh
- `.env` → `HIGGSFIELD_MCP_BEARER=…` (wird vom Callback gesetzt)

`pipeline.higgsfield.mcp_bearer()` liest zuerst den OAuth-Store (inkl. Auto-Refresh), dann die Env. `_invoke_mcp` bleibt unverändert und nutzt denselben Bearer.
