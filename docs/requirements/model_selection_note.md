# Model Selection Note — TruthLens

**Model:** Google **Gemini 3.5 Flash Lite** (`gemini-3.5-flash-lite`)
**Served via:** OpenAI-compatible interface at `https://generativelanguage.googleapis.com/v1beta/openai/`, called through the `openai` SDK (`langchain-openai` already a dependency). The native Gemini SDK is not used.
**Assessment date:** Week 2 (BSE4104 deliverable)

## Decision

Gemini 3.5 Flash Lite is a strong price-performance model with reasoning ability and a large context window, and it is essentially free on the Gemini free tier. TruthLens accesses it through Google's OpenAI-compatible endpoint so the app reuses the `openai`/`langchain-openai` stack already installed, stays testable with an offline mock client, and remains portable to other OpenAI-compatible providers if needed.

## 1. Capability

- **Best price-performance Flash model** for low-latency, high-volume tasks that require reasoning — suited to claim analysis, evidence comparison, contradiction detection and verdict generation.
- **1M-token context window**, ample for retrieved evidence plus the investigation trace.
- **Tool/function calling** and structured (JSON) output — required for the bounded agent tools (`search_web`, `search_x`, `query_corpus`).
- Verdicts are grounded in retrieved evidence and citations, not in model memory.
- OpenAI-compat layer covers Chat Completions; Gemini-specific parameters pass through `extra_body`.

## 2. Cost

| Item | Value |
|---|---|
| Free tier | ~1,000 requests/day per project (~15/min), no credit card, no expiry |
| Projected spend | **US$0** — capstone needs (~30 scenarios + dev/eval) fit the daily budget |
| If exceeded | Optional paid tier, still low-cost; not needed for MVP |

Request count is the binding constraint, so rate limiting and `429` handling drive design (below).

## 3. Latency

- Flash is optimised for fast responses; single calls are near-interactive.
- The main latency driver is the **bounded agent loop**, not the model. `MAX_ITERATIONS=5` caps rounds.
- An investigation uses ~1–5 requests, well within the 15-RPM budget even for back-to-back runs.

## 4. Privacy

- **Free tier:** prompts are sent to Google and Google **may use free-tier data to improve its products** (paid/Vertex tiers do not).
- Capstone policy (§6 of the brief): no confidential, personal or restricted data is sent to external AI services. TruthLens uses only public/synthetic/team-created evidence, so this is acceptable for the MVP — but **no user PII** must ever be sent to the model.
- Investigations are stored locally (SQLite + local vector store).

## 5. Access

- Free API key from Google AI Studio; permanent, no credit card, no institutional infrastructure; reachable from Uganda.
- Config via `.env`: `LLM_BASE_URL`, `GEMINI_API_KEY`, `MODEL_NAME=gemini-3.5-flash-lite` (already modelled in `.env.example`).
- Offline `mock` client is the fallback when no key is set — keeps CI/dev deterministic.

## Rate-limit management

- **429 → wait-and-retry with exponential backoff** (`tenacity` is already a dependency).
- The agent serialises model/tool calls, keeping requests per investigation low and safely inside the ~15 RPM / ~1,000 RPD envelope.
- Verify current figures in the AI Studio console, as quotas can shift.