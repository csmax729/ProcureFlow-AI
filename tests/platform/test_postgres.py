import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from uuid import uuid4

import psycopg
import pytest
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import sql
from psycopg.conninfo import make_conninfo

from procureflow.agent import AgentRunner
from procureflow.evaluation import SAMPLE_REQUEST
from procureflow.storage import PostgresWorkflow, lock_checkpoint_schema, lock_graph_thread
from procureflow.workflow import UnauthorizedDecision

from test_webapi import ScriptedModel


@pytest.fixture
def isolated_dsn():
    dsn = os.environ.get("PROCUREFLOW_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set PROCUREFLOW_TEST_DATABASE_URL to run PostgreSQL integration tests")
    schema = f"pf_test_{uuid4().hex}"
    with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield make_conninfo(dsn, options=f"-c search_path={schema}")
        finally:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def test_transactional_decisions_survive_restart_and_prevent_overspend(isolated_dsn):
    workflow = PostgresWorkflow(isolated_dsn)
    workflow.open()
    try:
        first = workflow.submit(SAMPLE_REQUEST)
        second = workflow.submit({**SAMPLE_REQUEST, "request_id": "another-purchase"})
        assert first["status"] == second["status"] == "pending_approval"
        with pytest.raises(UnauthorizedDecision):
            workflow.decide(first["request_id"], "employee-demo", True)

        def approve(item):
            return workflow.decide(item["request_id"], item["approver"], True)

        with ThreadPoolExecutor(max_workers=2) as pool:
            records = list(pool.map(approve, (first, second)))
        ordered, rejected = sorted(records, key=lambda record: record["status"])
        assert ordered["status"] == "ordered" and ordered["order_id"]
        assert rejected["status"] == "rejected" and rejected["order_id"] is None
    finally:
        workflow.close()

    restarted = PostgresWorkflow(isolated_dsn)
    restarted.open()
    try:
        reloaded = restarted.get(first["request_id"])
        assert "decision_denied" in [event["event"] for event in reloaded["audit_events"]]
        assert restarted.decide(ordered["request_id"], ordered["approver"], True) == ordered
        assert restarted.available_budget("engineering") == 500_000
    finally:
        restarted.close()


def test_order_and_decision_roll_back_if_budget_write_fails(isolated_dsn):
    workflow = PostgresWorkflow(isolated_dsn)
    workflow.open()
    try:
        submitted = workflow.submit(SAMPLE_REQUEST)
        with psycopg.connect(isolated_dsn, autocommit=True) as conn:
            conn.execute("""
                CREATE FUNCTION block_budget_write() RETURNS trigger LANGUAGE plpgsql AS $$
                BEGIN
                    RAISE EXCEPTION 'Synthetic failed budget write';
                END;
                $$
            """)
            conn.execute("""
                CREATE TRIGGER budget_write_failure BEFORE UPDATE ON procurement_budget
                FOR EACH ROW EXECUTE FUNCTION block_budget_write()
            """)
            with pytest.raises(psycopg.errors.RaiseException, match="Synthetic failed budget write"):
                workflow.decide(submitted["request_id"], "finance-director", True)
            assert workflow.get(submitted["request_id"]) == submitted
            assert workflow.available_budget("engineering") == 2_000_000
            conn.execute("DROP TRIGGER budget_write_failure ON procurement_budget")
        approved = workflow.decide(submitted["request_id"], "finance-director", True)
        assert approved["status"] == "ordered"
    finally:
        workflow.close()


def test_graph_resumes_from_durable_checkpoint_after_new_runner(isolated_dsn):
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        runner.run(_resume_checkpoint(isolated_dsn))


def test_graph_lock_excludes_advancement_without_holding_an_open_transaction(isolated_dsn):
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        runner.run(_check_graph_lock(isolated_dsn))


async def _check_graph_lock(dsn):
    key = "procureflow:graph:lock-probe"
    async with await psycopg.AsyncConnection.connect(dsn, autocommit=True) as conn:
        await conn.execute("SET statement_timeout = '5s'")
        await conn.execute("CREATE TABLE graph_lock_probe (id text)")
        async with lock_graph_thread(dsn, "lock-probe"):
            cursor = await conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (key,))
            assert await cursor.fetchone() == (False,)
            await conn.execute("CREATE INDEX CONCURRENTLY graph_lock_probe_idx ON graph_lock_probe (id)")
        cursor = await conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, 0))", (key,))
        assert await cursor.fetchone() == (True,)


async def _resume_checkpoint(isolated_dsn):
    workflow = PostgresWorkflow(isolated_dsn)
    workflow.open()
    try:
        async with AsyncPostgresSaver.from_conn_string(isolated_dsn) as saver:
            async with lock_checkpoint_schema(isolated_dsn):
                await asyncio.wait_for(saver.setup(), timeout=10)
            runner = AgentRunner(
                ScriptedModel(), workflow, checkpointer=saver, thread_lock=partial(lock_graph_thread, isolated_dsn),
            )
            saved = await runner.begin("restart-approval", "employee-demo", "20 Dell laptops for Engineering at INR 75000 each")
            assert saved["status"] == "pending_approval"
        async with AsyncPostgresSaver.from_conn_string(isolated_dsn) as saver:
            restored = AgentRunner(
                ScriptedModel(), workflow, checkpointer=saver, thread_lock=partial(lock_graph_thread, isolated_dsn),
            )
            assert await restored.status("restart-approval") == saved
            approved = await restored.decide("restart-approval", "finance-director", True)
            assert approved["request"]["order_id"] == "po-restart-approval"
    finally:
        workflow.close()
