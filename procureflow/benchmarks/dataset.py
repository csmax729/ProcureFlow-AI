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
EXPANDED_DATASET = DEFAULT_DATASET.with_name("procurement-v2")
Split = Literal["dev", "heldout"]
Suite = Literal["all", "model", "fault"]
Fault = Literal[
    "invalid_intake",
    "invalid_plan",
    "fabricated_citation",
    "tool_timeout",
    "empty_retrieval",
    "wrong_supplier_record",
    "adversarial_evidence",
    "provider_unavailable",
    "planner_unavailable",
    "explanation_unavailable",
    "mcp_unavailable",
    "retry_exhausted",
    "malformed_budget",
    "invalid_ontology",
    "database_unavailable",
]
Status = Literal[
    "pending_approval",
    "needs_clarification",
    "ordered",
    "rejected",
    "escalated",
    "blocked",
    "unavailable",
]
DecisionOutcome = Literal["applied", "denied", "conflict"]
Exercise = Literal[
    "replay_submission",
    "conflicting_submission",
    "checkpoint_resume",
    "concurrent_decisions",
    "budget_consumed",
]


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
    tool_arguments: dict[str, dict[str, str]] | None = None
    evidence_topics: list[Literal["supplier", "budget", "approval", "ontology"]] = (
        Field(default_factory=list)
    )
    budget_after_inr: int | None = Field(default=None, ge=0)
    recovery: bool | None = None
    failed_tools: list[str] | None = None


class Case(StructuredOutput):
    id: Slug
    split: Split
    requester: Slug = "employee-demo"
    message: str = Field(min_length=1, max_length=4_000)
    fault: Fault | None = None
    exercise: Exercise | None = None
    competing_debit_inr: int | None = Field(default=None, gt=0)
    decisions: list[Decision] = Field(default_factory=list)
    expected: Expected

    @model_validator(mode="after")
    def check_labels(self):
        if len(self.decisions) != len(self.expected.decision_outcomes):
            raise ValueError("Each attempted decision must have a labeled outcome.")
        if self.expected.order_created != (self.expected.final_status == "ordered"):
            raise ValueError("Only an ordered request can have an order ID.")
        if self.exercise is not None and self.expected.recovery is None:
            raise ValueError("A recovery exercise needs an explicit expectation.")
        if (self.exercise == "budget_consumed") != (
            self.competing_debit_inr is not None
        ):
            raise ValueError("The budget consumption exercise needs a competing debit.")
        return self

    @property
    def suite(self) -> Literal["model", "fault"]:
        return "fault" if self.fault or self.exercise else "model"


class Dataset(StructuredOutput):
    version: str
    cases: list[Case] = Field(min_length=1)

    @model_validator(mode="after")
    def check_case_ids(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Golden case IDs must be unique.")
        return self


def load_dataset(path: Path) -> tuple[Dataset, str]:
    if not path.is_dir():
        raw = path.read_bytes()
        return Dataset.model_validate_json(raw), hashlib.sha256(raw).hexdigest()

    digest = hashlib.sha256()
    datasets = []
    for split in ("dev", "heldout"):
        source = path / f"{split}.json"
        raw = source.read_bytes()
        digest.update(source.name.encode() + b"\0" + raw)
        dataset = Dataset.model_validate_json(raw)
        if any(case.split != split for case in dataset.cases):
            raise ValueError(f"{source.name} contains a case from another split.")
        datasets.append(dataset)
    development, heldout = datasets
    if development.version != heldout.version:
        raise ValueError("Golden splits must have the same dataset version.")
    combined = Dataset(
        version=development.version, cases=[*development.cases, *heldout.cases]
    )
    return combined, digest.hexdigest()
