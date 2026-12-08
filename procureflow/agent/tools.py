"""Read-only tool contracts and synthetic evidence used by the graph."""

import asyncio
from typing import Annotated, Protocol

from pydantic import Field

from ..workflow import (
    APPROVAL_POLICY,
    APPROVED_SUPPLIERS,
    BUDGET_POLICY,
    HIGH_VALUE_THRESHOLD_INR,
    SUPPLIER_POLICY,
)
from .models import EvidenceReference, Slug, StructuredOutput


class Workflow(Protocol):
    def submit(self, payload: dict) -> dict: ...
    def decide(self, request_id: str, actor: str, approved: bool) -> dict: ...
    def get(self, request_id: str) -> dict: ...
    def available_budget(self, department: str) -> int | None: ...


class ReadOnlyTools(Protocol):
    async def call(self, name: str, arguments: dict) -> dict: ...


class SupplierEvidence(EvidenceReference):
    supplier: Slug
    approved: bool


class BudgetEvidence(EvidenceReference):
    department: Slug
    available_budget_inr: Annotated[int, Field(ge=0)] | None


class PolicyEvidence(StructuredOutput):
    results: list[EvidenceReference] = Field(max_length=5)


class OntologyEvidence(StructuredOutput):
    department: Slug
    results: list[EvidenceReference] = Field(max_length=5)


class LocalEvidence:
    """Synthetic fixture adapter for the three supported read-only checks."""

    def __init__(self, workflow: Workflow) -> None:
        self._workflow = workflow

    async def call(self, name: str, arguments: dict) -> dict:
        if name == "supplier_lookup":
            supplier = arguments["supplier"]
            approved = supplier in APPROVED_SUPPLIERS
            supplier_status = "approved" if approved else "unapproved"
            return {
                "supplier": supplier,
                "approved": approved,
                "citation_id": f"supplier:{supplier}",
                "quote": f"The synthetic supplier register lists {supplier} as {supplier_status}.",
            }

        if name == "budget_lookup":
            department = arguments["department"]
            available = await asyncio.to_thread(
                self._workflow.available_budget, department
            )
            if available is None:
                quote = f"The synthetic budget register contains no allocation for {department}."
            else:
                quote = f"The synthetic budget register shows INR {available:,} available for {department}."
            return {
                "department": department,
                "available_budget_inr": available,
                "citation_id": f"budget:{department}",
                "quote": quote,
            }

        if name == "policy_search":
            return {
                "results": [
                    {
                        "citation_id": SUPPLIER_POLICY,
                        "quote": "Purchase requests require an approved supplier.",
                    },
                    {
                        "citation_id": BUDGET_POLICY,
                        "quote": "Available funds must cover the request when the purchase order is created.",
                    },
                    {
                        "citation_id": APPROVAL_POLICY,
                        "quote": (
                            f"Requests of INR {HIGH_VALUE_THRESHOLD_INR:,} or more require the finance "
                            "director. Smaller requests require the department manager. "
                            "The approver must be independent of the requester."
                        ),
                    },
                ]
            }

        if name == "ontology_check":
            return {"department": arguments["department"], "results": []}

        raise ValueError("Unknown read-only tool.")
