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

from src.config import Settings


class Container(containers.DeclarativeContainer):
    """Declarative container wiring the TruthLens application graph."""

    settings = providers.Dependency(instance_of=Settings)

    # --- Ports / infrastructure (concrete implementations, later weeks) ---
    # TODO(week 2): llm = providers.Singleton(OpenAILLMClient, ...)
    llm = providers.Object(None)
    # TODO(week 3): search / corpus
    search = providers.Object(None)
    corpus = providers.Object(None)
    # TODO(week 6): store = providers.Singleton(SQLiteInvestigationStore, ...)
    store = providers.Object(None)

    # --- Use cases ---
    # TODO(week 2-5): service = providers.Singleton(InvestigationService,
    #     llm=llm, search=search, corpus=corpus, store=store)
    service = providers.Object(None)
    # TODO(week 5): graph = providers.Singleton(build_agent_graph, ...)
    graph = providers.Object(None)