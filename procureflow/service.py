"""Production-shaped ASGI factories for the synthetic deployment."""

import asyncio
from contextlib import asynccontextmanager
from functools import partial

from fastapi import FastAPI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from starlette.applications import Starlette

from .agent import AgentRunner, build_model
from .security import MCP_SCOPES, OIDCVerifier, ServiceTokenProvider
from .settings import Settings
from .storage import PostgresWorkflow, lock_checkpoint_schema, lock_graph_thread
from .webapi import build_api


def api_factory() -> FastAPI:
    from .mcp_tools import MCPClient

    settings = Settings()
    dsn = settings.database_url.get_secret_value()
    if settings.mcp_client_secret is None or not settings.mcp_client_secret.get_secret_value():
        raise ValueError("PROCUREFLOW_MCP_CLIENT_SECRET is required for the API service.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        workflow = PostgresWorkflow(dsn)
        await asyncio.to_thread(workflow.open)
        try:
            async with AsyncConnectionPool(
                dsn, min_size=1, max_size=8, timeout=8, open=False,
                kwargs={"autocommit": True, "row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 5},
            ) as pool:
                await pool.wait(timeout=15)
                saver = AsyncPostgresSaver(pool)
                async with lock_checkpoint_schema(dsn):
                    await saver.setup()
                app.state.verifier = OIDCVerifier(settings.oidc_issuer, settings.api_audience, settings.jwks_url)
                token = ServiceTokenProvider(
                    settings.token_url, settings.mcp_client_id,
                    settings.mcp_client_secret.get_secret_value(), MCP_SCOPES,
                )
                app.state.runner = AgentRunner(
                    build_model(
                        settings.model_provider, model_name=settings.model_name,
                        ollama_base_url=settings.ollama_base_url, llamacpp_base_url=settings.llamacpp_base_url,
                        trace=settings.trace_model,
                    ),
                    workflow, tools=MCPClient(settings.mcp_url, token), checkpointer=saver,
                    thread_lock=partial(lock_graph_thread, dsn),
                )
                yield
        finally:
            await asyncio.to_thread(workflow.close)

    return build_api(settings.authorization_url, settings.public_token_url, lifespan=lifespan)


def mcp_factory() -> Starlette:
    from .evidence import KnowledgeGraph, PolicyIndex
    from .mcp_tools import build_mcp

    settings = Settings()
    workflow = PostgresWorkflow(settings.database_url.get_secret_value())
    verifier = OIDCVerifier(settings.oidc_issuer, settings.mcp_audience, settings.jwks_url)
    server = build_mcp(
        workflow, verifier, issuer=settings.oidc_issuer, resource_url=settings.mcp_resource_url,
        policy_retriever=PolicyIndex(), knowledge_graph=KnowledgeGraph(), allowed_client_id=settings.mcp_client_id,
        allowed_hosts=tuple(host.strip() for host in settings.mcp_allowed_hosts.split(",") if host.strip()),
    )
    app = server.streamable_http_app()
    sdk_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: Starlette):
        await asyncio.to_thread(workflow.open)
        try:
            async with sdk_lifespan(app):
                yield
        finally:
            await asyncio.to_thread(workflow.close)

    app.router.lifespan_context = lifespan
    return app
