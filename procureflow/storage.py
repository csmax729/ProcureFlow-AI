"""PostgreSQL persistence for the existing procurement rules and LangGraph threads."""

from collections.abc import AsyncIterator, Iterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager

from psycopg import AsyncConnection, Connection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from .workflow import (
    DEPARTMENT_BUDGETS,
    InvalidRequest,
    ProcureFlow,
    PurchaseRequest,
    RequestNotFound,
    RequestRecord,
    UnauthorizedDecision,
    validate_slug,
)


DDL = (
    """CREATE TABLE IF NOT EXISTS procurement_budget (
        department text PRIMARY KEY,
        available_inr bigint NOT NULL CHECK (available_inr >= 0)
    )""",
    """CREATE TABLE IF NOT EXISTS procurement_request (
        request_id text PRIMARY KEY,
        record jsonb NOT NULL,
        order_id text GENERATED ALWAYS AS (record ->> 'order_id') STORED UNIQUE,
        CHECK ((record #>> '{request,request_id}') = request_id)
    )""",
)


class PostgresWorkflow:
    """Lock one request and its department's balance, then invoke the original engine."""

    def __init__(self, dsn: str) -> None:
        self._pool = ConnectionPool(
            dsn, min_size=1, max_size=8, timeout=8, open=False,
            kwargs={"row_factory": dict_row, "connect_timeout": 5},
        )

    def open(self) -> None:
        try:
            self._pool.open(wait=True, timeout=15)
            with self._pool.connection() as conn:
                # API and tool services may start together against a fresh database.
                self._lock(conn, "procureflow:schema")
                for statement in DDL:
                    conn.execute(statement)
                for department, balance in DEPARTMENT_BUDGETS.items():
                    conn.execute(
                        "INSERT INTO procurement_budget VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        (department, balance),
                    )
        except BaseException:
            self._pool.close()
            raise

    def close(self) -> None:
        self._pool.close()

    @staticmethod
    def _lock(conn: Connection, key: str) -> None:
        conn.execute("SET LOCAL lock_timeout = '5s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))

    @staticmethod
    def _read(conn: Connection, request_id: str) -> RequestRecord | None:
        row = conn.execute(
            "SELECT record FROM procurement_request WHERE request_id = %s", (request_id,)
        ).fetchone()
        return None if row is None else RequestRecord.restore(row["record"])

    @contextmanager
    def _mutation(
        self, request_id: str, department_hint: str | None = None,
    ) -> Iterator[tuple[Connection, ProcureFlow, str]]:
        with self._pool.connection() as conn:
            self._lock(conn, f"procureflow:purchase:{request_id}")
            record = self._read(conn, request_id)
            department = record.request.department if record is not None else department_hint
            if department is None:
                raise RequestNotFound("No purchase request exists for that ID.")
            balance = conn.execute(
                "SELECT available_inr FROM procurement_budget WHERE department = %s FOR UPDATE",
                (department,),
            ).fetchone()
            budgets = {} if balance is None else {department: balance["available_inr"]}
            yield conn, ProcureFlow.for_transaction(budgets, record), department

    @staticmethod
    def _write(conn: Connection, request_id: str, document: dict) -> None:
        conn.execute(
            """INSERT INTO procurement_request (request_id, record) VALUES (%s, %s)
            ON CONFLICT (request_id) DO UPDATE SET record = EXCLUDED.record
            WHERE procurement_request.record IS DISTINCT FROM EXCLUDED.record""",
            (request_id, Jsonb(document)),
        )

    def submit(self, payload: dict) -> dict:
        purchase = PurchaseRequest.from_payload(payload)
        with self._mutation(purchase.request_id, purchase.department) as (conn, workflow, _):
            result = workflow.submit(payload)
            self._write(conn, purchase.request_id, workflow.storage_record(purchase.request_id))
            return result

    def decide(self, request_id: str, actor: str, approved: bool) -> dict:
        validate_slug(request_id, "request_id")
        validate_slug(actor, "actor")
        if type(approved) is not bool:
            raise InvalidRequest("approved must be true or false.")
        denial = None
        result = None
        with self._mutation(request_id) as (conn, workflow, department):
            try:
                result = workflow.decide(request_id, actor, approved)
            except UnauthorizedDecision as error:
                # Preserve the original engine's denied-attempt audit event.
                denial = error
            self._write(conn, request_id, workflow.storage_record(request_id))
            if result is not None and result["order_id"] is not None:
                conn.execute(
                    "UPDATE procurement_budget SET available_inr = %s WHERE department = %s",
                    (workflow.available_budget(department), department),
                )
        if denial is not None:
            raise denial
        assert result is not None
        return result

    def get(self, request_id: str) -> dict:
        validate_slug(request_id, "request_id")
        with self._pool.connection() as conn:
            record = self._read(conn, request_id)
        if record is None:
            raise RequestNotFound("No purchase request exists for that ID.")
        return record.snapshot()

    def list_requests(self) -> list[dict]:
        with self._pool.connection() as conn:
            rows = conn.execute("SELECT record FROM procurement_request ORDER BY request_id").fetchall()
        return [RequestRecord.restore(row["record"]).snapshot() for row in rows]

    def available_budget(self, department: str) -> int | None:
        validate_slug(department, "department")
        with self._pool.connection() as conn:
            row = conn.execute(
                "SELECT available_inr FROM procurement_budget WHERE department = %s", (department,)
            ).fetchone()
        return None if row is None else row["available_inr"]


@asynccontextmanager
async def _session_lock(dsn: str, key: str, timeout: str) -> AsyncIterator[None]:
    async with await AsyncConnection.connect(dsn, autocommit=True, connect_timeout=5) as conn:
        await conn.execute("SELECT set_config('lock_timeout', %s, false)", (timeout,))
        await conn.execute(
            "SELECT pg_advisory_lock(hashtextextended(%s, 0))",
            (key,),
        )
        try:
            yield
        finally:
            # Unlock before returning to the caller. Session close still covers lost connections.
            await conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, 0))", (key,))


def lock_checkpoint_schema(dsn: str) -> AbstractAsyncContextManager[None]:
    """Serialize migrations while PostgreSQL builds concurrent indexes."""
    return _session_lock(dsn, "procureflow:checkpoint-schema", "15s")


def lock_graph_thread(dsn: str, request_id: str) -> AbstractAsyncContextManager[None]:
    """Serialize graph resume and retry while model calls run outside a transaction."""
    return _session_lock(dsn, f"procureflow:graph:{request_id}", "5s")
