from shutil import copyfile

import pytest
from rdflib import Graph, Namespace

from procureflow.evidence import KnowledgeGraph
from procureflow.evidence.knowledge import DEFAULT_ONTOLOGY, PF, validate_graph

DEMO = Namespace("https://example.org/procureflow/demo/")


def test_knowledge_graph_passes_shapes_and_binds_the_department():
    knowledge = KnowledgeGraph()
    assert knowledge.validation.conforms
    assert knowledge.evidence("no-such-department") == []

    engineering = knowledge.evidence("engineering")
    operations = knowledge.evidence("operations")
    assert len(engineering) == len(operations) == 1
    assert engineering[0]["citation_id"] == "KG-APPROVER-engineering"
    assert engineering[0]["object"] == str(DEMO["engineering-manager"])
    assert engineering[0]["predicate"] == str(PF.hasApprover)
    assert operations[0]["object"] == str(DEMO["operations-manager"])


def test_missing_approver_fails_validation():
    graph = Graph().parse(DEFAULT_ONTOLOGY / "procurement.ttl", format="turtle")
    graph.remove((DEMO.engineering, PF.hasApprover, None))
    result = validate_graph(graph)
    assert not result.conforms
    assert "MinCountConstraintComponent" in result.report


def test_wrong_department_approver_blocks_graph_evidence(tmp_path):
    for file in ("procurement.owl", "shapes.ttl"):
        copyfile(DEFAULT_ONTOLOGY / file, tmp_path / file)
    graph = Graph().parse(DEFAULT_ONTOLOGY / "procurement.ttl", format="turtle")
    graph.set((DEMO.engineering, PF.hasApprover, DEMO["operations-manager"]))
    graph.serialize(tmp_path / "procurement.ttl", format="turtle")
    with pytest.raises(ValueError, match="approver must belong to that department"):
        KnowledgeGraph(tmp_path)
