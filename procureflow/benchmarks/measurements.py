"""Collect benchmark observations without changing the application workflow."""

import asyncio
import math
from statistics import median
from time import perf_counter

from pydantic import BaseModel

from ..agent import AgentModel, LocalEvidence, ReadOnlyTools


class ObservedModel:
    def __init__(self, model: AgentModel) -> None:
        self.model = model
        self.calls: list[dict] = []
        self.intake: dict | None = None

    async def _call(self, stage: str, operation, *args):
        start = perf_counter()
        succeeded = False
        try:
            output = await operation(*args)
            succeeded = True
            return output
        finally:
            self.calls.append(
                {
                    "stage": stage,
                    "succeeded": succeeded,
                    "latency_ms": elapsed_ms(start),
                }
            )

    async def extract(self, message: str):
        output = await self._call("intake", self.model.extract, message)
        if isinstance(output, BaseModel):
            self.intake = output.model_dump()
        elif isinstance(output, dict):
            self.intake = output.copy()
        return output

    async def plan(self, purchase: dict):
        return await self._call("plan", self.model.plan, purchase)

    async def explain(self, record: dict, evidence: list[dict]):
        return await self._call("explain", self.model.explain, record, evidence)


class ObservedTools:
    def __init__(self, tools: ReadOnlyTools) -> None:
        self.tools = tools
        self.calls: list[dict] = []

    async def call(self, name: str, arguments: dict) -> dict:
        call = {"name": name, "arguments": arguments.copy(), "succeeded": False}
        self.calls.append(call)
        result = await self.tools.call(name, arguments)
        call["succeeded"] = True
        return result


class IndexedEvidence(LocalEvidence):
    def __init__(self, workflow, policy_index, knowledge_graph) -> None:
        super().__init__(workflow)
        self.policy_index = policy_index
        self.knowledge_graph = knowledge_graph

    async def call(self, name: str, arguments: dict) -> dict:
        if name == "policy_search":
            rows = await asyncio.to_thread(
                self.policy_index.search, arguments["query"], 5
            )
            return {"results": references(rows)}
        if name == "ontology_check":
            department = arguments["department"]
            rows = await asyncio.to_thread(self.knowledge_graph.evidence, department)
            return {"department": department, "results": references(rows)}
        return await super().call(name, arguments)


def references(rows: list[dict]) -> list[dict]:
    return [{key: row[key] for key in ("citation_id", "quote")} for row in rows]


def elapsed_ms(start: float) -> float:
    return round((perf_counter() - start) * 1_000, 3)


def latency_summary(values: list[float]) -> dict:
    ordered = sorted(values)
    if not ordered:
        return {"count": 0, "median_ms": None, "p95_ms": None}
    return {
        "count": len(ordered),
        "median_ms": round(median(ordered), 3),
        "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1],
    }


def evidence_topic(citation_id: str) -> str | None:
    citation = citation_id.casefold()
    if citation.startswith(("supplier:", "supplier-", "supplier-eligibility#")):
        return "supplier"
    if citation.startswith(("budget:", "budget-", "budget-availability#")):
        return "budget"
    if citation.startswith(("approval-", "approval-routing#")):
        return "approval"
    if citation.startswith("kg-approver-"):
        return "ontology"
    return None


def reference_scores(snapshot: dict, expected_topics: list[str]) -> dict:
    if not expected_topics:
        return {
            "relevant_references": [],
            "evidence_sufficient": None,
            "explanation_complete": None,
            "factual_consistency": None,
        }
    references = snapshot["explanation_references"]
    available = {(item["citation_id"], item["quote"]) for item in snapshot["evidence"]}
    required = set(expected_topics)
    returned = {evidence_topic(citation_id) for citation_id, _ in available}
    topics = [evidence_topic(ref["citation_id"]) for ref in references]
    verified = all(
        (ref["citation_id"], ref["quote"]) in available for ref in references
    )
    result = snapshot["request"] or {}
    return {
        "relevant_references": [topic in required for topic in topics],
        "evidence_sufficient": required <= returned,
        "explanation_complete": required <= set(topics)
        and verified
        and snapshot["explanation"].splitlines()[0] == snapshot["reason"],
        "factual_consistency": bool(references)
        and verified
        and result.get("reason") == snapshot["reason"],
    }
