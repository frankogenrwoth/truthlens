"""Concrete embedding implementations.

- `GeminiEmbeddingClient` — uses the official OpenAI SDK against the Google
  Gemini OpenAI-compatibility endpoint with the Gemini Embedding 2 model
  (`gemini-embedding-2`), so the provider is swappable without touching
  application code.
- `MockEmbeddingClient` — fully offline, deterministic client for development
  and tests (used when no API key is configured).
"""

from __future__ import annotations

import hashlib
import math

from src.infrastructure.llm_client import DEFAULT_GEMINI_BASE_URL

DEFAULT_EMBEDDING_MODEL = "gemini-embedding-2"
DEFAULT_EMBEDDING_DIMENSIONS = 3072
MIN_EMBEDDING_DIMENSIONS = 128
MAX_EMBEDDING_DIMENSIONS = 3072


def _validate_dimensions(dimensions: int) -> None:
    if not MIN_EMBEDDING_DIMENSIONS <= dimensions <= MAX_EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"dimensions must be between {MIN_EMBEDDING_DIMENSIONS} and "
            f"{MAX_EMBEDDING_DIMENSIONS}, got {dimensions}"
        )


class GeminiEmbeddingClient:
    """Embeddings through the OpenAI SDK pointed at Gemini's OpenAI-compat host.

    Uses the Gemini Embedding 2 model (`gemini-embedding-2`), the multimodal
    embedding model of the Gemini API. Vectors are 3072-dimensional by
    default; pass `dimensions` (128–3072) to request a truncated vector —
    Gemini Embedding 2 auto-normalises truncated dimensions.

    Example wire-up:

        client = GeminiEmbeddingClient(api_key="<GEMINI key>")
        vector = client.embed("The sky is blue")
    """

    def __init__(
        self,
        *,
        model: str = DEFAULT_EMBEDDING_MODEL,
        api_key: str,
        base_url: str = DEFAULT_GEMINI_BASE_URL,
        dimensions: int | None = None,
        timeout: float = 60.0,
    ) -> None:
        from openai import OpenAI

        if not api_key:
            raise ValueError("api_key is required to initialise GeminiEmbeddingClient")
        if dimensions is not None:
            _validate_dimensions(dimensions)

        self.model = model
        self.dimensions = dimensions
        self._client = OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=2,
        )

    #def embed(self, text: str) -> list[float]:
        """Return the embedding vector for a single text.

        Raises `ValueError` when `text` is empty or whitespace-only.
        """
    #   if not text or not text.strip():
    #       raise ValueError("text must be a non-empty string")
    #  extra_body = (
    #        {"output_dimensionality": self.dimensions}
    #       if self.dimensions is not None
    #        else None
    #   )
    #    response = self._client.embeddings.create(
    #         model=self.model,
    #         input=text,
    #         extra_body=extra_body,
    #     )
    #     return list(response.data[0].embedding)

    def embed(self, text: str) -> list[float]:
        """Return the embedding vector for a single text.

        Raises `ValueError` when `text` is empty or whitespace-only.
        """
        if not text or not text.strip():
            raise ValueError("text must be a non-empty string")

        extra_body = (
            {"dimensions": self.dimensions}
            if self.dimensions is not None
            else None
        )

        response = self._client.embeddings.create(
            model=self.model,
            input=text,
            extra_body=extra_body,
        )

        embedding = list(response.data[0].embedding)

        if self.dimensions is not None and len(embedding) != self.dimensions:
            raise ValueError(
                f"Expected {self.dimensions}-dimensional embedding, "
                f"but provider returned {len(embedding)} dimensions"
            )

        return embedding

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per input text, in order.

        Issues one request per text: Gemini Embedding 2 aggregates multiple
        inputs in a single request into one shared vector, so per-item
        vectors must be requested individually. The SDK's built-in retries
        (`max_retries=2`) cover rate limits.

        Raises `ValueError` when any text is empty or whitespace-only.
        Empty list returns `[]`.
        """
        return [self.embed(text) for text in texts]


class MockEmbeddingClient:
    """Offline deterministic embeddings for development and tests.

    Vectors are seeded from the SHA-256 hash of the input text, so the same
    text always yields the same vector and different texts yield different
    vectors. Output is L2-normalised so cosine similarity is meaningful
    without further post-processing.
    """

    def __init__(
        self,
        *,
        model: str = "mock-embedding",
        dimensions: int = DEFAULT_EMBEDDING_DIMENSIONS,
    ) -> None:
        _validate_dimensions(dimensions)
        self.model = model
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        if not text or not text.strip():
            raise ValueError("text must be a non-empty string")
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        # Expand the 32-byte digest into `dimensions` floats in [-1, 1).
        values: list[float] = []
        counter = 0
        while len(values) < self.dimensions:
            block = hashlib.sha256(digest + counter.to_bytes(4, "big")).digest()
            for byte in block:
                values.append(byte / 127.5 - 1.0)
                if len(values) >= self.dimensions:
                    break
            counter += 1
        norm = math.sqrt(sum(v * v for v in values)) or 1.0
        return [v / norm for v in values]

    def embed_many(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(text) for text in texts]
