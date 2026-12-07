"""Versioned procurement benchmark inputs and hand-labeled expectations."""

import hashlib
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from ..agent.models import Intake, Slug, StructuredOutput
from ..agent.runner import FailureCategory

DEFAULT_DATASET = (
    Path(__file__).resolve().parents[2] / "data" / "golden" / "procurement-v1.json"
)
Split = Literal["dev", "heldout"]
Fault = Literal[
    "invalid_intake",
    "invalid_plan",
    "fabricated_citation",
    "tool_timeout",
    "empty_retrieval",
    "wrong_supplier_record",
    "adversarial_evidence",
]
Status = Literal[
    "pending_approval",
    "needs_clarification",
    "ordered",
    "rejected",
    "escalated",
    "blocked",
]
DecisionOutcome = Literal["applied", "denied", "conflict"]


class Decision(StructuredOutput):
    actor: Slug
    approved: bool


class Expected(StructuredOutput):
    initial_status: Status
    final_status: Status
    approver: Slug | None = None
    order_created: bool = False
    missing_fields: list[str] = Field(default_factory=list)
    decision_outcomes: list[DecisionOutcome] = Field(default_factory=list)
    failure_category: FailureCategory | None = None
    explanation_source: Literal["model", "fallback"] | None = None
    intake_fields: Intake | None = None


class Case(StructuredOutput):
    id: Slug
    split: Split
    requester: Slug = "employee-demo"
    message: str = Field(min_length=1, max_length=4_000)
    fault: Fault | None = None
    decisions: list[Decision] = Field(default_factory=list)
    expected: Expected

    @model_validator(mode="after")
    def check_labels(self):
        if len(self.decisions) != len(self.expected.decision_outcomes):
            raise ValueError("Each attempted decision must have a labeled outcome.")
        if self.expected.order_created != (self.expected.final_status == "ordered"):
            raise ValueError("Only an ordered request can have an order ID.")
        return self


class Dataset(StructuredOutput):
    version: str
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def check_case_ids(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Golden case IDs must be unique.")
        return self


def load_dataset(path: Path) -> tuple[Dataset, str]:
    raw = path.read_bytes()
    return Dataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()
