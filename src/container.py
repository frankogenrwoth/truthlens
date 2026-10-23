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
from src.adapters.mcp.schemas import SourceSummary
from src.adapters.mcp.server import SERVER_VERSION, build_mcp_server
from src.adapters.mcp.tools import McpToolset, parse_allowed_modes
from src.application.usecases.analyze_claim_usecase import AnalyzeClaimUseCase
from src.application.usecases.index_corpus_usecase import IndexCorpusUseCase
from src.config import ROOT_DIR, AgentBudget, Settings
from src.infrastructure.chunking import MarkdownChunker
from src.infrastructure.corpus import VectorCorpusRetriever
from src.infrastructure.corpus_reader import CorpusDirReader
from src.infrastructure.embedding_client import (
    GeminiEmbeddingClient,
    MockEmbeddingClient,
)
from src.infrastructure.guardrails import GuardrailService
from src.infrastructure.investigation_store import SqliteInvestigationStore
from src.infrastructure.llm_client import (
    GeminiLLMClient,
    MockLLMClient,
)
from src.infrastructure.persistence import SqliteEmbeddingStore
from src.infrastructure.pipeline.agent_tools import Critic
from src.infrastructure.prompt_loader import PromptLoader
from src.infrastructure.prompter import InteractiveMetadataPrompter
from src.infrastructure.search_client import MockSearchClient, TavilySearchClient
from src.infrastructure.tool_gateway import ToolGateway
from src.infrastructure.user_interaction import NonInteractiveUserInteraction
from src.infrastructure.vector_corpus import EmbeddingCorpusRetriever


def _store_for_reading(
    expose: bool,
    investigation_store: SqliteInvestigationStore,
) -> SqliteInvestigationStore | None:
    """The store the MCP surface may read from, or nothing at all.

    The MCP surface never writes, so the store it is given is used only
    to answer `get_investigation` and `list_investigations`. An operator
    who does not want stored cases visible over MCP switches them off.
    """
    return investigation_store if expose else None


def _source_register(reader: CorpusDirReader) -> list[SourceSummary]:
    """The corpus source register as MCP resource records."""
    return [
        SourceSummary(
            source_id=row.get("source_id", ""),
            title=row.get("title", ""),
            source_org=row.get("source_org", ""),
            source_url=row.get("source_url", ""),
            published=row.get("published", ""),
            document_type=row.get("document_type", ""),
            credibility_tier=row.get("credibility_tier", ""),
            corpus_area=row.get("corpus_area", ""),
            rag_role=row.get("rag_role", ""),
        )
        for row in reader.register_sources()
    ]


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

    # --- External web search (Tavily) ---
    search_client = providers.Selector(
        settings.provided.search_provider,
        tavily=providers.Singleton(
            TavilySearchClient,
            api_key=settings.provided.tavily_api_key,
        ),
        mock=providers.Singleton(MockSearchClient),
    )

    # --- Embeddings ---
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

    # --- Investigation history (the side-effecting `store_document` tool) ---
    store = providers.Singleton(
        SqliteInvestigationStore,
        db_path=settings.provided.sqlite_path,
    )

    # --- Corpus indexing pipeline ---
    embedding_store = providers.Singleton(
        SqliteEmbeddingStore,
        db_path=settings.provided.embedding_db_path,
    )
    corpus_reader = providers.Singleton(
        CorpusDirReader,
        register_csv=ROOT_DIR / "knowledge" / "corpus" / "Corpus_Source_Register.csv",
    )
    chunker = providers.Singleton(MarkdownChunker)
    metadata_prompter = providers.Singleton(InteractiveMetadataPrompter)

    # --- Retrieval (embeddings.db-backed, used by the pipeline's retrieve node) ---
    corpus = providers.Singleton(
        EmbeddingCorpusRetriever,
        store=embedding_store,
        embedder=embeddings,
    )

    # --- Authorized tool access (mode permissions enforced at call time) ---
    tool_gateway = providers.Singleton(
        ToolGateway,
        search=search_client,
        corpus=corpus,
    )

    # --- Human-in-the-loop (prompts for approval of side-effecting tools) ---
    # Defaults to the non-interactive implementation: the same container
    # backs the HTTP server, where there is no terminal to prompt and a
    # blocking read would stall a worker thread. `src/main.py` overrides
    # this with the console implementation for CLI runs.
    user_interaction = providers.Singleton(NonInteractiveUserInteraction)

    # --- Agent loop, per claim ---
    # One budget for the whole run: it bounds each claim's loop, the number
    # of claims extracted, the input size and the graph's own recursion
    # limit, so the graph cannot outrun the node-level stops.
    agent_budget = providers.Singleton(AgentBudget.from_settings, settings)

    # The critic is backed by the same LLM as the agent: it is a tool the
    # agent calls, not a separate service.
    critic = providers.Singleton(Critic, llm=llm, prompts=prompt_loader)

    # --- Content guardrail ---
    guardrail = providers.Singleton(
        GuardrailService,
        llm=llm,
        prompt=prompt_loader,
        enabled=settings.provided.guardrail_enabled,
    )

    # --- Claim-verification workflow (LangGraph pipeline) ---
    langchain_text_adapter = providers.Singleton(
        LangChainTextAdapter,
        llm=llm,
        prompts=prompt_loader,
        tools=tool_gateway,
        interaction=user_interaction,
        store=store,
        approval_enabled=settings.provided.tool_approval_required,
        budget=agent_budget,
        critic=critic,
        allowed_tools=settings.provided.allowed_tools,
        guardrail=guardrail,
    )

    # --- MCP-style interface (read-only) ---
    #
    # The MCP server gets its *own* workflow, wired without the store.
    # That is what makes the surface read-only: the pipeline only grows a
    # `save_verdict` node when it is handed a store, so with `store=None`
    # the graph the MCP server runs has no write path in it at all. The
    # CLI and HTTP workflows keep their store and their write path.
    mcp_workflow = providers.Singleton(
        LangChainTextAdapter,
        llm=llm,
        prompts=prompt_loader,
        tools=tool_gateway,
        interaction=user_interaction,
        store=None,
        approval_enabled=False,
        budget=agent_budget,
        critic=critic,
        allowed_tools=settings.provided.allowed_tools,
        historical_memory_enabled=False,
        guardrail=guardrail,
    )

    # The store is handed to the MCP surface for *reading* only. Setting
    # `MCP_EXPOSE_STORED_INVESTIGATIONS=false` withdraws even that.
    mcp_store = providers.Factory(
        _store_for_reading,
        settings.provided.mcp_expose_stored_investigations,
        store,
    )

    mcp_toolset = providers.Singleton(
        McpToolset,
        workflow=mcp_workflow,
        corpus=corpus,
        store=mcp_store,
        allowed_modes=providers.Factory(
            parse_allowed_modes,
            settings.provided.mcp_allowed_modes,
        ),
        max_input_chars=settings.provided.max_input_chars,
        max_top_k=settings.provided.mcp_max_top_k,
        max_list_limit=settings.provided.mcp_max_list_limit,
        source_register=providers.Factory(_source_register, corpus_reader),
    )

    mcp_server = providers.Singleton(
        build_mcp_server,
        toolset=mcp_toolset,
        server_version=SERVER_VERSION,
        call_timeout_seconds=settings.provided.mcp_call_timeout_seconds,
        host=settings.provided.app_host,
        port=settings.provided.app_port,
        streamable_http_path=settings.provided.mcp_http_path,
        stateless_http=settings.provided.mcp_stateless_http,
        dns_rebinding_protection=settings.provided.mcp_dns_rebinding_protection,
    )

    # --- Use cases ---
    service = providers.Singleton(
        AnalyzeClaimUseCase,
        workflow=langchain_text_adapter,
    )
    indexer = providers.Singleton(
        IndexCorpusUseCase,
        reader=corpus_reader,
        chunker=chunker,
        embedder=embeddings,
        store=embedding_store,
        prompter=metadata_prompter,
    )

    # TODO(week 5): graph = providers.Singleton(build_agent_graph, ...)
    graph = providers.Object(None)

