"""Validate and query the synthetic procurement ontology."""

from dataclasses import dataclass
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Literal, Namespace
from rdflib.plugins.sparql import prepareQuery

DEFAULT_ONTOLOGY = Path(__file__).resolve().parents[2] / "data" / "ontology"
PF = Namespace("https://example.org/procureflow#")

APPROVER_QUERY = prepareQuery(
    """
    SELECT ?department ?name ?approver ?approverHandle
    WHERE {
        ?department a pf:Department ; pf:handle ?departmentHandle ;
            rdfs:label ?name ; pf:hasApprover ?approver .
        ?approver a pf:Employee ; pf:handle ?approverHandle ; pf:belongsTo ?department .
    }
    ORDER BY ?approverHandle
    """,
    initNs={"pf": PF, "rdfs": Namespace("http://www.w3.org/2000/01/rdf-schema#")},
)


@dataclass(frozen=True)
class GraphValidation:
    conforms: bool
    report: str


class KnowledgeGraph:
    """Expose advisory relationship evidence only after the graph passes SHACL."""

    def __init__(self, ontology_dir: Path | str = DEFAULT_ONTOLOGY) -> None:
        directory = Path(ontology_dir)
        self._ontology = Graph().parse(directory / "procurement.owl", format="xml")
        self._shapes = Graph().parse(directory / "shapes.ttl", format="turtle")
        self._data = Graph().parse(directory / "procurement.ttl", format="turtle")
        self.validation = validate_graph(self._data, ontology=self._ontology, shapes=self._shapes)
        if not self.validation.conforms:
            raise ValueError(self.validation.report)

    def evidence(self, department: str) -> list[dict]:
        if not isinstance(department, str) or not department.strip():
            raise ValueError("Enter a department handle.")
        rows = self._data.query(APPROVER_QUERY, initBindings={"departmentHandle": Literal(department)})
        return [{
            "citation_id": f"KG-APPROVER-{department}",
            "quote": f"{name} has the assigned department approver {approver_handle}.",
            "source_id": "procurement.ttl",
            "subject": str(department_uri),
            "predicate": str(PF.hasApprover),
            "object": str(approver),
        } for department_uri, name, approver, approver_handle in rows]


def validate_graph(
    data: Graph,
    *,
    ontology: Graph | None = None,
    shapes: Graph | None = None,
) -> GraphValidation:
    if ontology is None:
        ontology = Graph().parse(DEFAULT_ONTOLOGY / "procurement.owl", format="xml")
    if shapes is None:
        shapes = Graph().parse(DEFAULT_ONTOLOGY / "shapes.ttl", format="turtle")
    conforms, _, report = validate(data, ont_graph=ontology, shacl_graph=shapes, inference="rdfs", meta_shacl=True)
    return GraphValidation(bool(conforms), str(report))
