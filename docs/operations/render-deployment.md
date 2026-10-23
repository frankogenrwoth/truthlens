# Deploying the MCP server on Render

TruthLens exposes a **read-only MCP server** over stdio locally and over
**MCP Streamable HTTP** for remote clients. This is the deployment guide for
a Render Web Service.

> The FastAPI REST API is a separate surface. It is *not* what this guide
> deploys. If you want `/api/v1` publicly, create a second service with
> `uvicorn src.main:app --host 0.0.0.0 --port $PORT`.

---

## 1. What gets deployed

| Item | Value |
|---|---|
| MCP endpoint | `https://<service-name>.onrender.com/mcp` |
| Health endpoint | `https://<service-name>.onrender.com/health` |
| Transport | `streamable-http` (stateless) |
| Bind address | `0.0.0.0:$PORT` |
| Auth | Optional shared bearer token via `MCP_API_KEY` |
| Surface | Read-only: `verify_claim`, `search_corpus`, `get_investigation`, `list_investigations` |

The service does **not** listen over stdio. `python -m src --mcp` by itself
is a stdio process and will never be reachable from the internet.

---

## 2. Before creating the service

### 2.1 Merge or select the right branch

The remote-MCP changes live on `feat/remote-mcp-http` (and, once merged,
`main`). `main` on its own may be older than `develop`, so confirm the branch
you select contains:

- `src/adapters/mcp/server.py` with Streamable HTTP support
- `mcp==1.30.0` in `requirements.txt`
- `embeddings.db` at the repository root

`render.yaml` deliberately omits a `branch` field, so Render follows the
branch the Blueprint is created from. After merging, create or sync the
Blueprint from `main`.

### 2.2 Keep the corpus index in the repo

`embeddings.db` is the pre-computed corpus index. It is committed on the
deployment branch because Render's free filesystem is ephemeral: a file
generated during one deploy does not survive the next one.

If you re-index the corpus locally, commit the updated `embeddings.db`:

```bash
python scripts/index_corpus.py --force
git add embeddings.db
git commit -m "chore: refresh corpus index for deployment"
```

The committed index was built with `gemini-embedding-2` at 3,072 dimensions.
If the deployment uses different embedding settings, the retriever treats the
index as drifted and returns no corpus results rather than mixing embedding
spaces.

---

## 3. Create the Render service

### Option A — Blueprint (`render.yaml`)

Commit `render.yaml` and create a **Blueprint** from this repository. Render
reads the service definition, prompts for the `sync: false` secrets, and
deploys.

### Option B — Manual Web Service

Use these fields:

| Field | Value |
|---|---|
| Name | `truthlens-mcp` |
| Language / Runtime | Python 3 |
| Branch | `feat/remote-mcp-http` (or `main` after merging) |
| Root Directory | **blank** |
| Build Command | `pip install -r requirements.txt` |
| Start Command | `python -m src --mcp --mcp-transport streamable-http --host 0.0.0.0 --port $PORT` |
| Health Check Path | `/health` |
| Compute | Free (for testing) |
| Region | closest to your users (Oregon is fine) |

`$PORT` is injected by Render. Do not hard-code `8000`; the platform routes
traffic only to the port it assigns.

---

## 4. Environment variables

| Variable | Required | Value / notes |
|---|---|---|
| `PYTHON_VERSION` | yes | `3.13.7` (also set in `.python-version`) |
| `APP_ENV` | yes | `production` |
| `LLM_PROVIDER` | yes | `gemini` |
| `LLM_API_KEY` | yes for real answers | Gemini key. `GEMINI_API_KEY` also works. Without it the app falls back to mock clients. |
| `MODEL_NAME` | optional | `gemini-3.5-flash-lite` |
| `EMBEDDING_MODEL` | yes | `gemini-embedding-2` — must match the committed index |
| `EMBEDDING_DIMENSIONS` | yes | `3072` — must match the committed index |
| `EMBEDDING_DB_PATH` | yes | `embeddings.db` (resolved against the repo root) |
| `MCP_ALLOWED_MODES` | yes | `corpus-only` by default. Add `grounded` only with a Tavily key. |
| `MCP_API_KEY` | strongly recommended | Shared bearer token for the public endpoint |
| `MCP_TRANSPORT` | optional | `streamable-http` (the start command also sets it) |
| `MCP_HTTP_PATH` | optional | `/mcp` |
| `MCP_STATELESS_HTTP` | optional | `true` |
| `MCP_DNS_REBINDING_PROTECTION` | optional | `false` — Render's public `Host` header is not in the SDK's localhost-only allow-list |
| `TAVILY_API_KEY` | only for web search | Leave unset for corpus-only |
| `DATABASE_URL` | optional | `sqlite:///data/truthlens.db`; ephemeral on the free plan |

Do **not** add the placeholder `NAME_OF_VARIABLE` entry. Delete it.

### Security note

Without `MCP_API_KEY`, anyone with the URL can call `verify_claim` and spend
your Gemini quota. Set a long random token and keep it out of git:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

This is a single operator token, not per-user authentication. If the service
is going to be public for longer than a demo, add OAuth or put it behind an
authenticated gateway.

---

## 5. Verify the deployment

### Health check

```bash
curl -i https://<service-name>.onrender.com/health
# HTTP/1.1 200 OK
# {"status":"ok","service":"truthlens"}
```

### MCP handshake with the Python SDK

```python
import asyncio
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

URL = "https://<service-name>.onrender.com/mcp"
TOKEN = "<your MCP_API_KEY>"

async def main():
    async with streamablehttp_client(
        URL, headers={"Authorization": f"Bearer {TOKEN}"}
    ) as (read, write, _):
        async with ClientSession(read, write) as session:
            info = await session.initialize()
            print(info.serverInfo.name, info.serverInfo.version)
            tools = await session.list_tools()
            print([tool.name for tool in tools.tools])

asyncio.run(main())
```

Expected tools: `verify_claim`, `search_corpus`, `get_investigation`,
`list_investigations`.

### A first call

```python
result = await session.call_tool(
    "search_corpus",
    {"query": "presidential term length", "top_k": 3},
)
print(result.content[0].text)
```

If the corpus is missing or was indexed with different embedding settings,
the result is an explanatory note rather than a protocol error.

---

## 6. Connecting MCP clients

Most clients accept a remote Streamable HTTP server directly:

```json
{
  "mcpServers": {
    "truthlens": {
      "type": "http",
      "url": "https://<service-name>.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <your MCP_API_KEY>"
      }
    }
  }
}
```

Clients that only support stdio can bridge to the remote endpoint with
[`mcp-remote`](https://www.npmjs.com/package/mcp-remote):

```json
{
  "mcpServers": {
    "truthlens": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "https://<service-name>.onrender.com/mcp",
        "--header",
        "Authorization: Bearer <your MCP_API_KEY>"
      ]
    }
  }
}
```

---

## 7. Free-plan limitations

- **Sleep after inactivity:** the service spins down after about 15 minutes
  without traffic. The first request afterwards pays a cold start
  (tens of seconds). Set `MCP_CALL_TIMEOUT_SECONDS` high enough for the
  first verification, or warm `/health` before a demo.
- **Ephemeral disk:** SQLite writes, including any investigation history,
  are lost on restart or redeploy. The MCP surface is read-only, so this
  only affects `get_investigation` / `list_investigations`.
- **Memory:** the free instance has 512 MB. The committed index is decoded
  with compact `array` storage and without duplicating each source document
  per chunk, which keeps a ~5,000-chunk/3,072-dimension index comfortably
  below that. Re-indexing at higher dimensions or adding many more documents
  increases memory use.
- **No persistent disk on free:** do not point `EMBEDDING_DB_PATH` at a
  writable path and expect it to survive a deploy. Ship the index in git or
  attach a paid disk.

---

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Build fails on Python version | Requested patch not available on Render | Use a version Render lists in its Python version selector, e.g. `3.13.7`, and keep `.python-version` in sync |
| Deploy starts then exits | Start command used stdio (`python -m src --mcp` with no transport) | Add `--mcp-transport streamable-http --host 0.0.0.0 --port $PORT` |
| `502` / port scan fails | Process bound `127.0.0.1` or `8000` instead of `$PORT` | Use `--host 0.0.0.0 --port $PORT` |
| Health works, MCP returns `421 Invalid Host header` | DNS-rebinding protection is on | Set `MCP_DNS_REBINDING_PROTECTION=false` |
| Every MCP call returns `401` | `MCP_API_KEY` is set but the client sends no token | Add `Authorization: Bearer …` |
| `search_corpus` returns no results | `embeddings.db` missing, or model/dimensions differ from the index | Commit the index and match `EMBEDDING_MODEL` / `EMBEDDING_DIMENSIONS` |
| `verify_claim` answers are mock-like | No `LLM_API_KEY`; provider fell back to `mock` | Add the Gemini key and redeploy |

---

## 9. Related files

- `render.yaml` — Render Blueprint for this service
- `src/adapters/mcp/server.py` — MCP tools, resources, transport configuration
- `src/main.py` — `--mcp`, `--mcp-transport`, bearer-token middleware
- `src/config.py` — MCP settings and `PORT` / `MCP_*` environment variables
- `.env.example` — local configuration template
