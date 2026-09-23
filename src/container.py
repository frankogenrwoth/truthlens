"""Composition container — dependency_injector wiring.

The container declares *providers* for every port/implementation the
application needs. Dependencies are injected by the container, so
nothing in the inner layers constructs its own collaborators.

Providers for layers that are not implemented yet resolve to `None` —
the API reports those endpoints as 501 until real providers are
wired in (weeks 3-6).
"""

from __future__ import annotations

from dependency_injector import containers, providers

from src.adapters.langchain_text_adapter import LangChainTextAdapter
from src.application.usecases.analyze_claim_usecase import AnalyzeClaimUseCase
from src.config import Settings
from src.infrastructure.corpus import SimpleCorpusRetriever
from src.infrastructure.embedding_client import (
    GeminiEmbeddingClient,
    MockEmbeddingClient,
)
from src.infrastructure.llm_client import (
    GeminiLLMClient,
    MockLLMClient,
)
from src.infrastructure.prompt_loader import PromptLoader


class Container(containers.DeclarativeContainer):
    """Declarative container wiring the TruthLens application graph."""

    settings = providers.Dependency(instance_of=Settings)

    # --- Ports / infrastructure (concrete implementations) ---
    llm = providers.Selector(
        settings.provided.llm_provider,
        gemini=providers.Singleton(
            GeminiLLMClient,
            model=settings.provided.model_name,
            api_key=settings.provided.llm_api_key,
            base_url=settings.provided.llm_base_url,
            temperature=settings.provided.model_temperature,
            max_tokens=settings.provided.model_max_tokens,
        ),
        mock=providers.Singleton(
            MockLLMClient,
            model=settings.provided.model_name,
        ),
    )
    # TODO(week 3): search / corpus
    search = providers.Object(None)
    corpus = providers.Singleton(SimpleCorpusRetriever)

    embeddings = providers.Selector(
        settings.provided.embedding_provider,
        gemini=providers.Singleton(
            GeminiEmbeddingClient,
            model=settings.provided.embedding_model,
            api_key=settings.provided.llm_api_key,
            base_url=settings.provided.llm_base_url,
            dimensions=settings.provided.embedding_dimensions,
        ),
        mock=providers.Singleton(
            MockEmbeddingClient,
            model="mock-embedding",
            dimensions=settings.provided.embedding_dimensions,
        ),
    )

    # --- Prompt store ---
    prompt_loader = providers.Singleton(PromptLoader)
    # TODO(week 6): store = providers.Singleton(SQLiteInvestigationStore, ...)
    store = providers.Object(None)

    # --- Claim-verification workflow (LangGraph pipeline) ---
    langchain_text_adapter = providers.Singleton(
        LangChainTextAdapter,
        llm=llm,
        prompts=prompt_loader,
        retriever=corpus,
    )

    # --- Use cases ---
    service = providers.Singleton(
        AnalyzeClaimUseCase,
        workflow=langchain_text_adapter,
    )
    # TODO(week 5): graph = providers.Singleton(build_agent_graph, ...)
    graph = providers.Object(None)