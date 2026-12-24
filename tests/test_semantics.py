from __future__ import annotations

import json
from pathlib import Path

import pytest
from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, XSD

from atwintology.config import DEFAULT_IRI_BASE
from atwintology.errors import (
    NotFoundError,
    QueryTimeout,
    ValidationError,
    ValidationFailedError,
)
from atwintology.semantics import (
    ATW,
    MAPPINGS,
    ONTOLOGY_NS,
    _execute_mapping,
    _infer,
    _load_rows,
    _owner_wide_scope,
    _prepare_query,
    execute_query,
    render_r2rml,
    run_query_subprocess,
    shapes_graph,
    tbox_graph,
)


def _seed(runtime) -> None:
    runtime.service.define(
        owner="alice",
        scope="human",
        term="safe",
        definition="covered by tests, reversible, and no data loss",
    )
    runtime.service.define(
        owner="alice",
        scope="agent",
        model="atlas",
        term="safe",
        definition="reversible only",
    )


def test_tbox_uses_open_standards_and_infers_the_lane_kind(runtime):
    tbox = tbox_graph()
    assert (ATW.Sense, RDF.type, OWL.Class) in tbox
    assert (ATW.HumanLexicon, RDF.type, OWL.Class) in tbox
    assert (ATW.Definition, RDF.type, OWL.Class) in tbox
    assert (ATW.Term, RDF.type, OWL.Class) in tbox
    assert (ATW.HumanLexicon, OWL.disjointWith, ATW.AgentLexicon) in tbox

    _seed(runtime)
    graph, built = runtime.semantics.graph("alice")
    assert built["focused"] is False
    inferred, info = _infer(graph)
    assert info["consistent"] is True
    assert info["contradictions"] == []
    human = set(inferred.subjects(RDF.type, ATW.HumanLexicon))
    agent = set(inferred.subjects(RDF.type, ATW.AgentLexicon))
    assert human, "owl:hasValue should type the human lexicon"
    assert agent, "owl:hasValue should type the agent lexicon"
    assert all(str(item).endswith(("human%3Aalice", "human:alice")) for item in human)
    assert all("agent%3A" in str(item) or "agent:" in str(item) for item in agent)


def test_r2rml_file_is_rendered_from_the_mapping_table(runtime):
    del runtime
    expected = render_r2rml(DEFAULT_IRI_BASE)
    asset = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "atwintology"
        / "ontology"
        / "mappings.ttl"
    )
    assert asset.read_text(encoding="utf-8") == expected
    graph = Graph()
    graph.parse(data=expected, format="turtle")
    rr = "http://www.w3.org/ns/r2rml#"
    triples_maps = set(graph.subjects(RDF.type, URIRef(rr + "TriplesMap")))
    assert len(triples_maps) == len(MAPPINGS)
    assert (ONTOLOGY_NS + "map_owner") in {str(item) for item in triples_maps}
    tables = {
        str(item)
        for item in graph.objects(None, URIRef(rr + "tableName"))
    }
    assert "v_sense_index" in tables
    assert "sense_approvals" in tables
    datatypes = set(graph.objects(None, URIRef(rr + "datatype")))
    assert XSD.dateTime in datatypes


def test_validation_conforms_is_deterministic_and_read_only(runtime):
    _seed(runtime)
    connection = runtime.service.db.connection()
    before = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    first = runtime.semantics.validate("alice")
    after = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    second = runtime.semantics.validate("alice")
    assert before == after
    assert first["conforms"] is True
    assert first["shacl_conforms"] is True
    assert first["results"] == []
    assert first["shacl_result_count"] == 0
    assert first["owl"]["consistent"] is True
    assert first["owl"]["contradictions"] == []
    assert first["dangling_count"] == 0
    assert first["digest"] == second["digest"]
    assert first["shapes_digest"]
    assert first["tbox_digest"]


def test_owl_reports_functional_same_as_and_disjoint_contradictions():
    graph = tbox_graph()
    sense = URIRef(DEFAULT_IRI_BASE + "sense/900")
    one = URIRef(DEFAULT_IRI_BASE + "definition/901")
    two = URIRef(DEFAULT_IRI_BASE + "definition/902")
    graph.add((sense, RDF.type, ATW.Sense))
    graph.add((sense, ATW.currentRevision, one))
    graph.add((sense, ATW.currentRevision, two))
    graph.add((one, RDF.type, ATW.Definition))
    graph.add((two, RDF.type, ATW.Definition))
    _, same_info = _infer(graph)
    pairs = {(item["from"], item["to"]) for item in same_info["inferred_same_as"]}
    assert any("definition/901" in left and "definition/902" in right for left, right in pairs)
    assert same_info["consistent"] is True

    conflict = tbox_graph()
    resource = URIRef(DEFAULT_IRI_BASE + "owner/conflict")
    conflict.add((resource, RDF.type, ATW.Owner))
    conflict.add((resource, RDF.type, ATW.Lexicon))
    _, conflict_info = _infer(conflict)
    assert conflict_info["consistent"] is False
    assert conflict_info["contradictions"]


def test_mapping_reports_a_missing_parent_as_dangling_not_silent(runtime):
    _seed(runtime)
    with runtime.service.db.read_transaction() as conn:
        selection = _owner_wide_scope(conn, "alice", include_evidence=True)
        rows = _load_rows(
            conn,
            selection,
            include_evidence=True,
            include_occurrences=False,
        )
    rows["sense_revisions"] = []
    _, report = _execute_mapping(rows, DEFAULT_IRI_BASE)
    assert report["dangling_count"] > 0
    assert report["dangling"]
    assert {item["parent"] for item in report["dangling"]} == {"definition"}


def test_shacl_finds_the_relation_conflict_and_approval_refuses(runtime):
    _seed(runtime)
    with runtime.service.db.transaction() as conn:
        human = conn.execute(
            "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.kind = 'human'"
        ).fetchone()["id"]
        agent = conn.execute(
            "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.kind = 'agent'"
        ).fetchone()["id"]
        for kind in ("equivalent", "contrast"):
            conn.execute(
                "INSERT INTO sense_relations "
                "(a_sense_id, b_sense_id, kind, note, created_at) "
                "VALUES (?, ?, ?, 'probe', 1)",
                (human, agent, kind),
            )
    report = runtime.semantics.validate("alice")
    assert report["conforms"] is False
    assert any(
        "never both equivalent and contrasting" in (result["message"] or "")
        for result in report["results"]
    )
    before = runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM sense_approvals"
    ).fetchone()[0]
    with pytest.raises(ValidationFailedError) as exc:
        runtime.service.approve(owner="alice", sense_id=int(agent))
    after = runtime.service.db.connection().execute(
        "SELECT COUNT(*) FROM sense_approvals"
    ).fetchone()[0]
    assert after == before
    assert exc.value.report["conforms"] is False
    assert exc.value.report["shacl_conforms"] is False


def test_graph_occurrence_scope_is_explicit(runtime):
    _seed(runtime)
    runtime.service.ingest(
        owner="alice",
        text="Make the migration safe before shipping.",
        author_kind="human",
        author_name="Alice",
        role="user",
        source="chat",
    )
    with_occurrences, built_with = runtime.semantics.graph(
        "alice", include_occurrences=True
    )
    without_occurrences, built_without = runtime.semantics.graph(
        "alice", include_occurrences=False
    )
    assert built_with["includes_occurrences"] is True
    assert built_without["includes_occurrences"] is False
    assert list(with_occurrences.subjects(RDF.type, ATW.Occurrence))
    assert not list(without_occurrences.subjects(RDF.type, ATW.Occurrence))
    assert built_with["abox_triples"] > built_without["abox_triples"]


def test_describe_exposes_classes_properties_rules_and_mapping(runtime):
    _seed(runtime)
    data = runtime.semantics.describe("alice")
    assert data["vocabulary"] == ONTOLOGY_NS
    labels = {item["label"] for item in data["classes"]}
    assert {"Sense", "Definition", "Approval", "Language act"} <= labels
    assert len(data["properties"]) > 30
    assert data["rules"]
    messages = " ".join(
        message for rule in data["rules"] for message in rule["messages"]
    )
    assert "revision" in messages
    assert data["mapping_digest"]
    assert "sense_approvals" in render_r2rml(runtime.config.iri_base)


def test_export_formats_serialize_and_turtle_round_trips(runtime):
    _seed(runtime)
    for fmt, parser_format in (
        ("turtle", "turtle"),
        ("nt", "nt"),
        ("xml", "xml"),
        ("json-ld", "json-ld"),
    ):
        exported = runtime.semantics.export("alice", fmt)
        assert exported["format"] == fmt
        assert exported["text"].strip()
        graph = Graph()
        graph.parse(data=exported["text"], format=parser_format)
        assert len(graph) == exported["triples"]


def test_execute_query_asks_both_with_and_without_inference(runtime):
    _seed(runtime)
    graph, _ = runtime.semantics.graph("alice")
    explicit = execute_query(
        graph,
        "ASK { ?lane a atw:HumanLexicon }",
        limit=10,
        infer=False,
    )
    inferred = execute_query(
        graph,
        "ASK { ?lane a atw:HumanLexicon }",
        limit=10,
        infer=True,
    )
    assert explicit["boolean"] is False
    assert inferred["boolean"] is True
    assert inferred["warnings"] == []
    assert inferred["inferred_triples"] > 0


def test_bound_sparql_returns_owner_rows_and_limits(runtime):
    _seed(runtime)
    runtime.service.define(
        owner="bob",
        scope="human",
        term="other",
        definition="belongs to another ledger",
    )
    connection = runtime.service.db.connection()
    before = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    result = runtime.semantics.query(
        "alice",
        "SELECT ?sense WHERE { ?sense a atw:Sense } ORDER BY ?sense",
        limit=10,
    )
    after = connection.execute(
        "SELECT value FROM meta WHERE key = 'mutation_epoch'"
    ).fetchone()[0]
    assert before == after
    assert result["row_count"] == 2
    assert result["truncated"] is False
    assert result["inferred"] is True
    assert result["digest"]

    truncated = runtime.semantics.query(
        "alice",
        "SELECT ?sense WHERE { ?sense a atw:Sense } ORDER BY ?sense",
        limit=1,
    )
    assert truncated["row_count"] == 1
    assert truncated["truncated"] is True

    ask = runtime.semantics.query(
        "alice", "ASK { ?sense a atw:Sense }", limit=10
    )
    assert ask["boolean"] is True
    assert ask["columns"] == ["boolean"]

    lanes = runtime.semantics.query(
        "alice",
        "SELECT ?lane WHERE { ?lane a atw:HumanLexicon }",
        limit=10,
    )
    assert lanes["row_count"] == 1

    with pytest.raises(NotFoundError):
        runtime.semantics.query("nobody", "ASK { ?s ?p ?o }")
    with pytest.raises(ValidationError):
        runtime.semantics.query("alice", "ASK { ?s ?p ?o }", limit=0)
    with pytest.raises(ValidationError):
        runtime.semantics.query("alice", "ASK { ?s ?p ?o }", limit=1_001)
    with pytest.raises(ValidationError):
        runtime.semantics.query("alice", "ASK { ?s ?p ?o }", infer="yes")


@pytest.mark.parametrize(
    ("query", "fragment"),
    [
        (
            "SELECT * WHERE { SERVICE <http://example.invalid/sparql> { ?s ?p ?o } }",
            "SERVICE",
        ),
        ("SELECT * FROM <http://example.invalid/g> WHERE { ?s ?p ?o }", "FROM"),
        ("INSERT DATA { <urn:s> <urn:p> <urn:o> }", "could not be parsed"),
        (
            "SELECT * WHERE { ?s ?p ?o . FILTER(REGEX(STR(?o), 'x')) }",
            "REGEX",
        ),
        (
            "SELECT * WHERE { ?s ?p ?o . BIND(REPLACE(STR(?o), 'x', 'y') AS ?seen) }",
            "REPLACE",
        ),
        ("SELECT * WHERE { ?s atw:supersedes+ ?o }", "Unbounded"),
        ("SELECT * WHERE { ?s atw:supersedes* ?o }", "Unbounded"),
        ("CONSTRUCT { ?s ?p ?o } WHERE { ?s ?p ?o }", "Only SELECT and ASK"),
    ],
)
def test_sparql_refuses_the_unsafe_surface(query, fragment):
    with pytest.raises(ValidationError) as exc:
        _prepare_query(query)
    assert fragment in exc.value.message


def test_sparql_refuses_oversized_query_shapes():
    with pytest.raises(ValidationError) as exc:
        _prepare_query("SELECT * WHERE { ?s ?p ?o }" + " " * 17_000)
    assert "too long" in exc.value.message
    with pytest.raises(ValidationError) as exc:
        _prepare_query("SELECT * WHERE { ?s ?p ?o }\n" * 401)
    assert "too many lines" in exc.value.message
    with pytest.raises(ValidationError) as exc:
        _prepare_query("SELECT * WHERE { " + " ?s ?p ?o ." * 65 + " }")
    assert "too many triple patterns" in exc.value.message


def test_query_timeout_is_reported_without_leaking(runtime):
    _seed(runtime)
    with pytest.raises(QueryTimeout):
        run_query_subprocess(
            runtime.config.db_path,
            "alice",
            "ASK { ?s a atw:Sense }",
            iri_base=runtime.config.iri_base,
            limit=10,
            timeout_s=0.001,
        )


def test_mapping_asset_parses_and_shapes_are_native_shacl(runtime):
    del runtime
    shapes = shapes_graph()
    assert (None, RDF.type, URIRef("http://www.w3.org/ns/shacl#NodeShape")) in shapes
    assert len(set(shapes.subjects(RDF.type, URIRef("http://www.w3.org/ns/shacl#NodeShape")))) >= 12
    text = json.dumps({item.name: item.table for item in MAPPINGS})
    assert "v_sense_index" in text
