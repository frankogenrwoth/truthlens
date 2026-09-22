# Embedding Model Selection Note — TruthLens

**Model:** Google **Gemini Embedding 2** (`gemini-embedding-2`)
**Served via:** OpenAI-compatible interface at `https://generativelanguage.googleapis.com/v1beta/openai/`, called through the `openai` SDK — the same stack as the chat model (see [model_selection_note.md](model_selection_note.md)). The native Gemini SDK is not used.
**Client:** `src/infrastructure/embedding_client.py` (`GeminiEmbeddingClient`, with an offline `MockEmbeddingClient` twin)
**Assessment date:** Week 3 (BSE4104 deliverable)

## Decision

Gemini Embedding 2 is TruthLens's primary embedding model for chunking, indexing and vector similarity search over the controlled knowledge corpus. It is the latest Gemini embedding model (stable since April 2026), maps text, images, video, audio and PDFs into one unified vector space across 100+ languages, and is accessed through the same OpenAI-compatible endpoint and API key as the chat model — so the RAG pipeline reuses the installed `openai` stack, stays testable with an offline mock client, and needs no additional SDK dependency.

## 1. Capability

- **Multimodal embeddings** — text, image, video, audio and PDF inputs share one embedding space, leaving room for a future multimodal corpus without a model change.
- **8,192-token input limit** — far above the 512-token chunk size (`CHUNK_SIZE=512` in `.env.example`), so no chunk is truncated.
- **Flexible output dimensions (128–3072, recommended 768/1536/3072)** via Matryoshka Representation Learning — vectors can be truncated to save storage without retraining, and Gemini Embedding 2 auto-normalises truncated dimensions so cosine similarity works out of the box.
- **100+ languages** — relevant for a Ugandan audience and multilingual claims.
- No `task_type` parameter: retrieval intent is expressed as instructions in the input prompt (documented Google guidance for Embedding 2).

## 2. Cost

| Item | Value |
|---|---|
| Free tier | Covered by the same AI Studio key as the chat model |
| Projected spend | **US$0** — corpus embedding is a one-off indexing pass over a small controlled corpus |
| Dependency cost | None — reuses `openai==3.13.0` already in `requirements.txt` |

## 3. Latency

- Embeddings are computed once at indexing time, not per investigation; retrieval itself is a local vector-store lookup.
- Query embedding is a single near-interactive request per search.
- The client issues **one request per text** because Gemini Embedding 2 aggregates multiple inputs in a single request into one shared vector; per-item vectors must be requested individually (SDK retries handle 429s).

## 4. Privacy

- **Same free-tier caveat as the chat model:** Google may use free-tier data to improve its products. TruthLens sends only public/synthetic/team-created corpus text — **no user PII**, per capstone policy §6.
- Embeddings and the vector store are held locally (`data/vectorstore/`).

## 5. Access

- Same `GEMINI_API_KEY` / `LLM_API_KEY` and `LLM_BASE_URL` already configured in `.env` — no new credentials.
- Offline `MockEmbeddingClient` is the fallback for development and tests, keeping CI deterministic.
- Defaults: `EMBEDDING_MODEL=gemini-embedding-2`, `EMBEDDING_DIMENSIONS=3072` (see `.env.example`).

## Alternatives considered

| Model | Why not chosen |
|---|---|
| `gemini-embedding-001` | Text-only, 2,048-token limit, no auto-normalisation of truncated vectors; superseded by Embedding 2 |
| sentence-transformers (local) | Matches the initial architecture sketch, but adds a heavy model dependency and lowers embedding quality versus Gemini Embedding 2 |
| OpenAI `text-embedding-3` | Second provider and second API key for no benefit — Gemini already serves both chat and embeddings |

## Rate-limit management

- SDK-level retry with exponential backoff (`max_retries=2` on the OpenAI client), matching the chat client.
- Indexing runs serially over a small corpus, keeping requests well inside the free-tier envelope.

## Migration warning

Embedding spaces of `gemini-embedding-001` and `gemini-embedding-2` are **incompatible** — any vectors generated with another model must be re-embedded when switching to Gemini Embedding 2.
