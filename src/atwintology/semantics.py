"""ATWINtology's semantic layer: RDF facts, OWL rules, SHACL checks, R2RML map.

Write the meaning down as explicit data in open standards, reason over it with
OWL, check it with SHACL, and map the classes to where their data lives.

* ``ontology/atwintology.ttl`` is the T-Box (classes, properties, axioms).
* ``ontology/shapes.ttl`` is the closed-world check (the rules data must meet).
* ``MAPPINGS`` below is the mapping from SQLite tables to RDF; ``render_r2rml``
  serializes the same table as R2RML for other tools.

The A-Box is never stored; it is materialized from the SQLite store by the
mapping on demand. The hot path (lookup, search, ingest) still reads SQLite
directly, so adding the semantic layer does not tax ordinary writes.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
# The bounded SPARQL worker runs a fixed interpreter/module with no shell.
import subprocess  # nosec B404
import sys
import tempfile
import threading
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

from rdflib import Graph, Literal, Namespace, URIRef
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.plugins.sparql import prepareQuery

from .config import DEFAULT_IRI_BASE, Config
from .db import Database
from .errors import (
    AtwintologyError,
    BusyError,
    NotFoundError,
    QueryTimeout,
    SemanticError,
    StorageError,
    ValidationError,
)

LOG = logging.getLogger(__name__)

ONTOLOGY_NS = "https://atwintology.example/ns#"
ATW = Namespace(ONTOLOGY_NS)
SCHEMA = Namespace("https://schema.org/")
SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
SH = Namespace("http://www.w3.org/ns/shacl#")
PROV = Namespace("http://www.w3.org/ns/prov#")

ASSET_DIR = Path(__file__).with_name("ontology")
TBOX_TEXT = (ASSET_DIR / "atwintology.ttl").read_text(encoding="utf-8")
SHAPES_TEXT = (ASSET_DIR / "shapes.ttl").read_text(encoding="utf-8")
TBOX_DIGEST = hashlib.sha256(TBOX_TEXT.encode("utf-8")).hexdigest()
SHAPES_DIGEST = hashlib.sha256(SHAPES_TEXT.encode("utf-8")).hexdigest()

MAX_QUERY_CHARS = 16_000
MAX_QUERY_LINES = 400
MAX_QUERY_ROWS = 1_000
DEFAULT_QUERY_LIMIT = 200
MAX_QUERY_PATTERNS = 64
QUERY_TIMEOUT_S = 30.0
MAX_REPORTED_DANGLING = 25
MAX_REPORTED_RESULTS = 200
MAX_REPORTED_SAME_AS = 25

_PLACEHOLDER = re.compile(r"\{([^{}]+)\}")
_PREFIXES: dict[str, Namespace] = {
    "atw": ATW,
    "schema": SCHEMA,
    "skos": SKOS,
    "prov": PROV,
    "rdf": Namespace(str(RDF)),
    "rdfs": Namespace(str(RDFS)),
    "owl": Namespace(str(OWL)),
    "xsd": Namespace(str(XSD)),
}


# ---------------------------------------------------------------------------
# The mapping table: one place that says which column becomes which triple.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LiteralColumn:
    """A column that becomes a literal. ``coerce='epoch'`` converts epoch ms."""

    column: str
    datatype: URIRef | None = None
    coerce: str | None = None


@dataclass(frozen=True)
class Reference:
    """A foreign-key join. The object IRI is the parent row's subject."""

    parent: str
    joins: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Edge:
    """One predicate-object pair of a subject map."""

    predicate: URIRef
    column: LiteralColumn | None = None
    reference: Reference | None = None


@dataclass(frozen=True)
class SubjectMap:
    """One SQL table (or view) projected to RDF subjects."""

    name: str
    table: str
    template: str
    classes: tuple[URIRef, ...] = ()
    edges: tuple[Edge, ...] = ()


def _lit(predicate: URIRef, column: str) -> Edge:
    return Edge(predicate, LiteralColumn(column))


def _int(predicate: URIRef, column: str) -> Edge:
    return Edge(predicate, LiteralColumn(column, XSD.integer))


def _dec(predicate: URIRef, column: str) -> Edge:
    return Edge(predicate, LiteralColumn(column, XSD.decimal))


def _epoch(predicate: URIRef, column: str) -> Edge:
    return Edge(predicate, LiteralColumn(column, XSD.dateTime, "epoch"))


def _ref(predicate: URIRef, parent: str, *joins: tuple[str, str]) -> Edge:
    return Edge(predicate, reference=Reference(parent, tuple(joins)))


MAPPINGS: tuple[SubjectMap, ...] = (
    SubjectMap(
        "owner",
        "owners",
        "owner/{id}",
        (ATW.Owner,),
        (
            _lit(RDFS.label, "label"),
            _epoch(ATW.createdAt, "created_at"),
        ),
    ),
    SubjectMap(
        "lexicon",
        "lexicons",
        "lexicon/{id}",
        (ATW.Lexicon,),
        (
            _ref(ATW.owner, "owner", ("owner_id", "id")),
            _lit(ATW.kind, "kind"),
            _lit(ATW.model, "model"),
            _lit(RDFS.label, "label"),
            _epoch(ATW.createdAt, "created_at"),
            _epoch(ATW.updatedAt, "updated_at"),
        ),
    ),
    SubjectMap(
        "term",
        "terms",
        "term/{id}",
        (ATW.Term,),
        (
            _ref(SCHEMA.inDefinedTermSet, "lexicon", ("lexicon_id", "id")),
            _lit(ATW.normalizedForm, "norm"),
            _lit(RDFS.label, "display"),
            _lit(ATW.stem, "stem"),
            _epoch(ATW.createdAt, "created_at"),
            _epoch(ATW.updatedAt, "updated_at"),
        ),
    ),
    SubjectMap(
        "surface",
        "term_surfaces",
        "surface/{term_id}/{surface}",
        (ATW.Surface,),
        (
            _ref(ATW.surfaceOf, "term", ("term_id", "id")),
            _lit(ATW.surface, "surface"),
            _int(ATW["count"], "count"),
            _epoch(ATW.firstSeen, "first_seen"),
        ),
    ),
    SubjectMap(
        "sense",
        "v_sense_index",
        "sense/{id}",
        (ATW.Sense,),
        (
            _ref(SKOS.inScheme, "lexicon", ("lexicon_id", "id")),
            _ref(ATW.senseOf, "term", ("term_id", "id")),
            _lit(SKOS.definition, "definition"),
            _lit(SKOS.prefLabel, "term_display"),
            _dec(ATW.confidence, "confidence"),
            _lit(ATW.source, "source"),
            _lit(ATW.model, "model"),
            _int(ATW.usageCount, "usage_count"),
            _epoch(ATW.createdAt, "created_at"),
            _epoch(ATW.updatedAt, "updated_at"),
            _epoch(ATW.firstSeen, "first_seen"),
            _epoch(ATW.lastSeen, "last_seen"),
            _ref(ATW.currentRevision, "definition", ("current_revision_id", "id")),
            _ref(ATW.approvedRevision, "definition", ("approved_revision_id", "id")),
        ),
    ),
    SubjectMap(
        "definition",
        "sense_revisions",
        "definition/{id}",
        (ATW.Definition,),
        (
            _ref(ATW.revisionOf, "sense", ("sense_id", "id")),
            _lit(ATW.definitionText, "definition"),
            _lit(ATW.source, "source"),
            _lit(ATW.model, "model"),
            _dec(ATW.confidence, "confidence"),
            _ref(ATW.observation, "observation", ("observation_id", "id")),
            _epoch(ATW.observedAt, "observed_at"),
            _epoch(ATW.createdAt, "created_at"),
            _lit(ATW.note, "note"),
        ),
    ),
    SubjectMap(
        "observation",
        "observations",
        "observation/{id}",
        (ATW.Observation,),
        (
            _ref(ATW.observedIn, "lexicon", ("lexicon_id", "id")),
            _lit(ATW.observedText, "text"),
            _lit(ATW.authorKind, "author_kind"),
            _lit(ATW.authorName, "author_name"),
            _lit(ATW.model, "model"),
            _lit(ATW.role, "role"),
            _lit(ATW.source, "source"),
            _lit(ATW.conversation, "conversation_id"),
            _epoch(ATW.observedAt, "observed_at"),
            _epoch(ATW.createdAt, "created_at"),
        ),
    ),
    SubjectMap(
        "occurrence",
        "occurrences",
        "occurrence/{id}",
        (ATW.Occurrence,),
        (
            _ref(ATW.occurrenceOf, "term", ("term_id", "id")),
            _ref(ATW.occurrenceIn, "observation", ("observation_id", "id")),
            _ref(ATW.occurrenceSense, "sense", ("sense_id", "id")),
            _int(ATW["count"], "count"),
            _epoch(ATW.observedAt, "observed_at"),
        ),
    ),
    SubjectMap(
        "clarification",
        "clarifications",
        "clarification/{id}",
        (ATW.Clarification,),
        (
            _ref(ATW.raises, "sense", ("a_sense_id", "id")),
            _ref(ATW.raises, "sense", ("b_sense_id", "id")),
            _lit(ATW.question, "question"),
            _lit(ATW.status, "status"),
            _lit(ATW.resolution, "resolution"),
            _lit(ATW.note, "note"),
            _epoch(ATW.createdAt, "created_at"),
            _epoch(ATW.resolvedAt, "resolved_at"),
        ),
    ),
    SubjectMap(
        "relation",
        "sense_relations",
        "relation/{id}",
        (ATW.Relation,),
        (
            _ref(ATW.relates, "sense", ("a_sense_id", "id")),
            _ref(ATW.relates, "sense", ("b_sense_id", "id")),
            _lit(ATW.relationKind, "kind"),
            _lit(ATW.note, "note"),
            _epoch(ATW.createdAt, "created_at"),
        ),
    ),
    SubjectMap(
        "approval",
        "sense_approvals",
        "approval/{id}",
        (ATW.Approval,),
        (
            _ref(ATW.approvalOf, "sense", ("sense_id", "id")),
            _ref(ATW.approvesRevision, "definition", ("revision_id", "id")),
            _lit(ATW.decision, "decision"),
            _lit(ATW.approvedBy, "approver"),
            _lit(ATW.validationDigest, "validation_digest"),
            _int(ATW.validationTriples, "validation_triples"),
            _lit(ATW.note, "note"),
            _epoch(ATW.createdAt, "created_at"),
        ),
    ),
    SubjectMap(
        "act",
        "language_acts",
        "act/{id}",
        (ATW.LanguageAct,),
        (
            _lit(ATW.actKind, "kind"),
            _ref(ATW.aboutTerm, "term", ("term_id", "id")),
            _ref(ATW.aboutSense, "sense", ("sense_id", "id")),
            _ref(ATW.fromLexicon, "lexicon", ("from_lexicon_id", "id")),
            _lit(ATW.note, "text"),
            _lit(ATW.authorKind, "from_kind"),
            _lit(ATW.model, "from_model"),
            _epoch(ATW.createdAt, "created_at"),
        ),
    ),
    # The inverse views. The T-Box declares the inverse axioms; these maps make
    # both directions present in the closed-world graph SHACL checks, so a
    # missing edge is a violation rather than something only a reasoner sees.
    SubjectMap(
        "term_has_sense",
        "v_sense_index",
        "term/{term_id}",
        (),
        (_ref(ATW.hasSense, "sense", ("id", "id")),),
    ),
    SubjectMap(
        "term_has_surface",
        "term_surfaces",
        "term/{term_id}",
        (),
        (
            _ref(
                ATW.hasSurface,
                "surface",
                ("term_id", "term_id"),
                ("surface", "surface"),
            ),
        ),
    ),
)

MAPPINGS_BY_NAME = {item.name: item for item in MAPPINGS}


# ---------------------------------------------------------------------------
# Graph construction.
# ---------------------------------------------------------------------------


def _bind(graph: Graph) -> None:
    graph.bind("atw", ATW)
    graph.bind("schema", SCHEMA)
    graph.bind("skos", SKOS)
    graph.bind("prov", PROV)
    graph.bind("sh", SH)
    graph.bind("rdf", RDF)
    graph.bind("rdfs", RDFS)
    graph.bind("owl", OWL)
    graph.bind("xsd", XSD)


def tbox_graph() -> Graph:
    graph = Graph()
    _bind(graph)
    graph.parse(data=TBOX_TEXT, format="turtle")
    return graph


def shapes_graph() -> Graph:
    graph = Graph()
    _bind(graph)
    graph.parse(data=SHAPES_TEXT, format="turtle")
    return graph


def _chunks(values: Iterable[Any], size: int = 400) -> Iterable[list[Any]]:
    batch: list[Any] = []
    for value in values:
        batch.append(value)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def _subject(iri_base: str, template: str, row: Mapping[str, Any]) -> URIRef | None:
    names = _PLACEHOLDER.findall(template)
    for name in names:
        if row.get(name) is None:
            return None

    def replace(match: re.Match[str]) -> str:
        return quote(str(row[match.group(1)]), safe="")

    return URIRef(iri_base + _PLACEHOLDER.sub(replace, template))


def _literal(row: Mapping[str, Any], column: LiteralColumn) -> Literal | None:
    value = row.get(column.column)
    if value is None:
        return None
    if column.coerce == "epoch":
        try:
            milliseconds = int(value)
        except (TypeError, ValueError) as exc:
            raise StorageError(
                "A stored timestamp is not epoch milliseconds",
                hint="Run doctor and restore from a verified backup.",
            ) from exc
        try:
            moment = datetime.fromtimestamp(milliseconds / 1000.0, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise StorageError(
                "A stored timestamp is outside the representable range",
                hint="Run doctor and restore from a verified backup.",
            ) from exc
        text = moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return Literal(text, datatype=XSD.dateTime)
    if column.datatype == XSD.integer:
        try:
            return Literal(int(value), datatype=XSD.integer)
        except (TypeError, ValueError) as exc:
            raise StorageError(
                "A stored integer column is not an integer",
                hint="Run doctor and restore from a verified backup.",
            ) from exc
    if column.datatype == XSD.decimal:
        return Literal(str(value), datatype=XSD.decimal)
    text = str(value)
    if text == "":
        return None
    if column.datatype is not None:
        return Literal(text, datatype=column.datatype)
    return Literal(text)


def _fetch_in(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    ids: Iterable[Any],
    order: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for chunk in _chunks(sorted(set(ids))):
        marks = ",".join("?" for _ in chunk)
        sql = f"SELECT * FROM {table} WHERE {column} IN ({marks}) {order}"
        rows.extend(dict(row) for row in conn.execute(sql, tuple(chunk)).fetchall())
    return rows


@dataclass(frozen=True)
class _Selection:
    owner: str
    lexicons: frozenset[str]
    terms: frozenset[int]
    senses: frozenset[int]
    observations: frozenset[int]
    focused: bool


def _owner_wide_scope(
    conn: sqlite3.Connection, owner: str, include_evidence: bool
) -> _Selection:
    lexicon_rows = conn.execute(
        "SELECT id FROM lexicons WHERE owner_id = ? ORDER BY id", (owner,)
    ).fetchall()
    lexicon_ids = frozenset(str(row["id"]) for row in lexicon_rows)
    term_ids: set[int] = set()
    sense_ids: set[int] = set()
    for chunk in _chunks(sorted(lexicon_ids)):
        marks = ",".join("?" for _ in chunk)
        term_ids.update(
            int(row["id"])
            for row in conn.execute(
                f"SELECT id FROM terms WHERE lexicon_id IN ({marks})", tuple(chunk)
            ).fetchall()
        )
        sense_ids.update(
            int(row["id"])
            for row in conn.execute(
                f"SELECT id FROM v_sense_index WHERE lexicon_id IN ({marks})", tuple(chunk)
            ).fetchall()
        )
    observations: frozenset[int] = frozenset()
    if include_evidence:
        observations = frozenset(
            int(row["id"])
            for row in conn.execute(
                "SELECT id FROM observations WHERE owner_id = ?", (owner,)
            ).fetchall()
        )
    return _Selection(
        owner,
        lexicon_ids,
        frozenset(term_ids),
        frozenset(sense_ids),
        observations,
        False,
    )


def _focus_scope(
    conn: sqlite3.Connection,
    owner: str,
    focus_sense_ids: Sequence[int],
    include_evidence: bool,
) -> _Selection:
    wanted = {int(value) for value in focus_sense_ids}
    meta_rows = conn.execute(
        "SELECT s.id AS sense_id, s.term_id AS term_id, t.lexicon_id AS lexicon_id "
        "FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?",
        (owner,),
    ).fetchall()
    meta = {
        int(row["sense_id"]): (int(row["term_id"]), str(row["lexicon_id"]))
        for row in meta_rows
    }
    missing = wanted - meta.keys()
    if missing:
        raise NotFoundError("That sense does not belong to this owner")
    relation_rows = conn.execute(
        "SELECT a_sense_id, b_sense_id FROM sense_relations r "
        "WHERE r.a_sense_id IN (SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?) "
        "OR r.b_sense_id IN (SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?)",
        (owner, owner),
    ).fetchall()
    clarification_rows = conn.execute(
        "SELECT a_sense_id, b_sense_id FROM clarifications WHERE owner_id = ?",
        (owner,),
    ).fetchall()
    pairs = [
        (int(row["a_sense_id"]), int(row["b_sense_id"])) for row in relation_rows
    ] + [
        (int(row["a_sense_id"]), int(row["b_sense_id"]))
        for row in clarification_rows
    ]
    senses = set(wanted)
    terms = {meta[sense][0] for sense in senses}
    stable = False
    for _ in range(8):
        before = (len(senses), len(terms))
        senses.update(
            sense for sense, (term, _) in meta.items() if term in terms
        )
        for a, b in pairs:
            if a in senses or b in senses:
                senses.update((a, b))
        terms.update(meta[sense][0] for sense in senses if sense in meta)
        if (len(senses), len(terms)) == before:
            stable = True
            break
    if not stable:
        return _owner_wide_scope(conn, owner, include_evidence)
    terms.update(meta[sense][0] for sense in senses if sense in meta)
    senses.update(sense for sense, (term, _) in meta.items() if term in terms)
    lexicons = {
        meta[sense][1] for sense in senses if sense in meta
    }
    observations: set[int] = set()
    if include_evidence:
        for chunk in _chunks(sorted(senses)):
            marks = ",".join("?" for _ in chunk)
            rows = conn.execute(
                "SELECT DISTINCT observation_id FROM sense_revisions "
                f"WHERE sense_id IN ({marks}) AND observation_id IS NOT NULL",
                tuple(chunk),
            ).fetchall()
            observations.update(int(row["observation_id"]) for row in rows)
        for chunk in _chunks(sorted(observations)):
            marks = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT DISTINCT lexicon_id FROM observations WHERE id IN ({marks})",
                tuple(chunk),
            ).fetchall()
            lexicons.update(str(row["lexicon_id"]) for row in rows)
    return _Selection(
        owner,
        frozenset(lexicons),
        frozenset(terms),
        frozenset(senses),
        frozenset(observations),
        True,
    )


def _load_rows(
    conn: sqlite3.Connection,
    selection: _Selection,
    include_evidence: bool,
    include_occurrences: bool,
) -> dict[str, list[dict[str, Any]]]:
    owner_row = conn.execute(
        "SELECT * FROM owners WHERE id = ?", (selection.owner,)
    ).fetchone()
    if owner_row is None:
        raise NotFoundError("That owner has no lexicon store")
    rows: dict[str, list[dict[str, Any]]] = {
        "owners": [dict(owner_row)],
        "lexicons": _fetch_in(
            conn, "lexicons", "id", selection.lexicons, "ORDER BY id"
        ),
        "terms": _fetch_in(conn, "terms", "id", selection.terms, "ORDER BY id"),
        "v_sense_index": _fetch_in(
            conn, "v_sense_index", "id", selection.senses, "ORDER BY id"
        ),
        "term_surfaces": [],
        "sense_revisions": _fetch_in(
            conn,
            "sense_revisions",
            "sense_id",
            selection.senses,
            "ORDER BY id",
        ),
        "observations": [],
        "occurrences": [],
        "clarifications": [],
        "sense_relations": [],
        "sense_approvals": [],
        "language_acts": [],
    }
    for chunk in _chunks(sorted(selection.terms)):
        marks = ",".join("?" for _ in chunk)
        rows["term_surfaces"].extend(
            dict(row)
            for row in conn.execute(
                f"SELECT * FROM term_surfaces WHERE term_id IN ({marks}) "
                "ORDER BY term_id, surface",
                tuple(chunk),
            ).fetchall()
        )
    if include_evidence:
        rows["observations"] = _fetch_in(
            conn, "observations", "id", selection.observations, "ORDER BY id"
        )
    if include_evidence and include_occurrences:
        for chunk in _chunks(sorted(selection.observations)):
            marks = ",".join("?" for _ in chunk)
            found = conn.execute(
                f"SELECT * FROM occurrences WHERE observation_id IN ({marks}) ORDER BY id",
                tuple(chunk),
            ).fetchall()
            rows["occurrences"].extend(
                dict(row)
                for row in found
                if int(row["term_id"]) in selection.terms
            )
    rows["clarifications"] = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM clarifications WHERE owner_id = ? ORDER BY id",
            (selection.owner,),
        ).fetchall()
        if int(row["a_sense_id"]) in selection.senses
        or int(row["b_sense_id"]) in selection.senses
    ]
    relation_rows = conn.execute(
        "SELECT * FROM sense_relations ORDER BY id"
    ).fetchall()
    rows["sense_relations"] = [
        dict(row)
        for row in relation_rows
        if int(row["a_sense_id"]) in selection.senses
        or int(row["b_sense_id"]) in selection.senses
    ]
    rows["sense_approvals"] = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM sense_approvals WHERE owner_id = ? ORDER BY id",
            (selection.owner,),
        ).fetchall()
        if int(row["sense_id"]) in selection.senses
    ]
    rows["language_acts"] = [
        dict(row)
        for row in conn.execute(
            "SELECT * FROM language_acts WHERE owner_id = ? ORDER BY id",
            (selection.owner,),
        ).fetchall()
        if int(row["term_id"]) in selection.terms
    ]
    return rows


def _execute_mapping(
    rows: Mapping[str, list[dict[str, Any]]], iri_base: str
) -> tuple[Graph, dict[str, Any]]:
    graph = Graph()
    _bind(graph)
    subjects: dict[str, list[tuple[URIRef, dict[str, Any]]]] = {}
    for item in MAPPINGS:
        entries: list[tuple[URIRef, dict[str, Any]]] = []
        for row in rows.get(item.table, []):
            subject = _subject(iri_base, item.template, row)
            if subject is not None:
                entries.append((subject, row))
        subjects[item.name] = entries
    index_cache: dict[tuple[str, tuple[str, ...]], dict[tuple[Any, ...], URIRef]] = {}

    def parent_subject(reference: Reference, row: dict[str, Any]) -> tuple[str, URIRef | None]:
        child_values = tuple(row.get(child) for child, _ in reference.joins)
        if any(value is None or value == "" for value in child_values):
            return "skip", None
        parent_columns = tuple(parent for _, parent in reference.joins)
        cache_key = (reference.parent, parent_columns)
        index = index_cache.get(cache_key)
        if index is None:
            index = {}
            for parent_subject_iri, parent_row in subjects.get(reference.parent, []):
                key = tuple(parent_row.get(column) for column in parent_columns)
                if any(value is None for value in key):
                    continue
                existing = index.get(key)
                if existing is not None and existing != parent_subject_iri:
                    raise StorageError(
                        "The semantic mapping has an ambiguous join",
                        hint="Run doctor; two parent rows share one join key.",
                    )
                index[key] = parent_subject_iri
            index_cache[cache_key] = index
        found = index.get(child_values)
        if found is None:
            return "dangling", None
        return "ok", found

    dangling: list[dict[str, Any]] = []
    dangling_count = 0
    for item in MAPPINGS:
        for subject, row in subjects[item.name]:
            for class_iri in item.classes:
                graph.add((subject, RDF.type, class_iri))
            for edge in item.edges:
                if edge.column is not None:
                    literal = _literal(row, edge.column)
                    if literal is None:
                        continue
                    graph.add((subject, edge.predicate, literal))
                    continue
                if edge.reference is None:
                    continue
                status, target = parent_subject(edge.reference, row)
                if status == "skip":
                    continue
                if status == "dangling":
                    dangling_count += 1
                    if len(dangling) < MAX_REPORTED_DANGLING:
                        dangling.append(
                            {
                                "map": item.name,
                                "predicate": str(edge.predicate),
                                "subject": str(subject),
                                "parent": edge.reference.parent,
                                "row_id": row.get("id"),
                            }
                        )
                    continue
                if target is None:
                    raise StorageError(
                        "The semantic mapping resolved no parent subject",
                        hint="Run doctor; the join index is inconsistent.",
                    )
                graph.add((subject, edge.predicate, target))
    return graph, {"dangling": dangling, "dangling_count": dangling_count}


def _add_derived(
    graph: Graph, rows: Mapping[str, list[dict[str, Any]]], iri_base: str
) -> None:
    for row in rows.get("sense_relations", []):
        left = _subject(
            iri_base, "sense/{id}", {"id": row["a_sense_id"]}
        )
        right = _subject(
            iri_base, "sense/{id}", {"id": row["b_sense_id"]}
        )
        if left is None or right is None:
            continue
        kind = str(row.get("kind") or "")
        if kind == "equivalent":
            graph.add((left, ATW.equivalentTo, right))
        elif kind == "contrast":
            graph.add((left, ATW.contrastsWith, right))
    by_sense: dict[int, list[dict[str, Any]]] = {}
    for row in rows.get("sense_revisions", []):
        by_sense.setdefault(int(row["sense_id"]), []).append(row)
    for revisions in by_sense.values():
        revisions.sort(key=lambda row: (int(row["observed_at"]), int(row["id"])))
        previous: URIRef | None = None
        for row in revisions:
            current = _subject(iri_base, "definition/{id}", row)
            if current is None:
                continue
            if previous is not None:
                graph.add((current, ATW.supersedes, previous))
                graph.add((previous, ATW.supersededBy, current))
            previous = current


def _digest(abox: Graph) -> str:
    digest = hashlib.sha256()
    digest.update(TBOX_TEXT.encode("utf-8"))
    digest.update(b"\n")
    for line in sorted(abox.serialize(format="nt").splitlines()):
        digest.update(line.encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


def _add_taxonomy(
    graph: Graph,
    conn: sqlite3.Connection,
    owner: str,
    sense_ids: Iterable[int],
    iri_base: str,
) -> None:
    """Add the lightweight owner taxonomy to the semantic graph."""
    classes = conn.execute(
        "SELECT id, name, norm, parent_id, description FROM taxonomy_classes "
        "WHERE owner_id = ? ORDER BY id",
        (owner,),
    ).fetchall()
    if not classes:
        return
    class_iris = {
        int(row["id"]): _subject(iri_base, "class/{id}", {"id": row["id"]})
        for row in classes
    }
    for row in classes:
        class_iri = class_iris[int(row["id"])]
        if class_iri is None:
            continue
        graph.add((class_iri, RDF.type, ATW.TaxonomyClass))
        graph.add((class_iri, SKOS.prefLabel, Literal(str(row["name"]))))
        graph.add((class_iri, SKOS.notation, Literal(str(row["norm"]))))
        if row["description"]:
            graph.add((class_iri, SKOS.definition, Literal(str(row["description"]))))
        parent_id = row["parent_id"]
        if parent_id is not None and int(parent_id) in class_iris:
            parent_iri = class_iris[int(parent_id)]
            if parent_iri is not None:
                graph.add((class_iri, SKOS.broader, parent_iri))
                graph.add((parent_iri, SKOS.narrower, class_iri))
    selected = [int(value) for value in sense_ids]
    for chunk in _chunks(selected):
        marks = ",".join("?" for _ in chunk)
        assignments = conn.execute(
            "SELECT sc.sense_id, sc.class_id FROM sense_classes sc "
            "JOIN taxonomy_classes c ON c.id = sc.class_id "
            "WHERE c.owner_id = ? AND sc.sense_id IN (" + marks + ")",
            (owner, *chunk),
        ).fetchall()
        for row in assignments:
            sense_iri = _subject(
                iri_base, "sense/{id}", {"id": row["sense_id"]}
            )
            class_iri = class_iris.get(int(row["class_id"]))
            if sense_iri is None or class_iri is None:
                continue
            graph.add((sense_iri, ATW.inClass, class_iri))
            graph.add((class_iri, ATW.classOf, sense_iri))


def build_graph(
    conn: sqlite3.Connection,
    owner: str,
    *,
    iri_base: str = DEFAULT_IRI_BASE,
    focus_sense_ids: Sequence[int] | None = None,
    include_evidence: bool = True,
    include_occurrences: bool = True,
) -> tuple[Graph, dict[str, Any]]:
    """Materialize one owner's A-Box from the store and merge in the T-Box."""
    if focus_sense_ids:
        selection = _focus_scope(conn, owner, focus_sense_ids, include_evidence)
    else:
        selection = _owner_wide_scope(conn, owner, include_evidence)
    rows = _load_rows(conn, selection, include_evidence, include_occurrences)
    abox, mapping_report = _execute_mapping(rows, iri_base)
    _add_derived(abox, rows, iri_base)
    _add_taxonomy(abox, conn, owner, selection.senses, iri_base)
    digest = _digest(abox)
    tbox = tbox_graph()
    total = abox + tbox
    report = {
        "owner": owner,
        "iri_base": iri_base,
        "focused": selection.focused,
        "abox_triples": len(abox),
        "tbox_triples": len(tbox),
        "triples": len(total),
        "digest": digest,
        "tbox_digest": TBOX_DIGEST,
        "dangling": mapping_report["dangling"],
        "dangling_count": mapping_report["dangling_count"],
        "includes_evidence": include_evidence,
        "includes_occurrences": include_occurrences and include_evidence,
    }
    return total, report


# ---------------------------------------------------------------------------
# OWL-RL inference and the closed-world SHACL check.
# ---------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _disjoint_groups() -> tuple[frozenset[URIRef], ...]:
    graph = tbox_graph()
    groups: list[frozenset[URIRef]] = []
    for node in graph.subjects(RDF.type, OWL.AllDisjointClasses):
        members = graph.value(node, OWL.members)
        if members is None:
            continue
        items = [item for item in graph.items(members) if isinstance(item, URIRef)]
        if len(items) > 1:
            groups.append(frozenset(items))
    for left, right in graph.subject_objects(OWL.disjointWith):
        if isinstance(left, URIRef) and isinstance(right, URIRef):
            groups.append(frozenset((left, right)))
    return tuple(groups)


def _contradictions(graph: Graph) -> list[dict[str, Any]]:
    types: dict[URIRef, set[URIRef]] = {}
    for subject, class_iri in graph.subject_objects(RDF.type):
        if isinstance(subject, URIRef) and isinstance(class_iri, URIRef):
            types.setdefault(subject, set()).add(class_iri)
    found: list[dict[str, Any]] = []
    for resource, classes in types.items():
        if OWL.Nothing in classes:
            found.append(
                {
                    "iri": str(resource),
                    "types": sorted(str(item) for item in classes),
                    "rule": "owl:Nothing",
                }
            )
        for group in _disjoint_groups():
            overlap = classes & group
            if len(overlap) > 1:
                found.append(
                    {
                        "iri": str(resource),
                        "types": sorted(str(item) for item in overlap),
                        "rule": "owl:disjointWith",
                    }
                )
    found.sort(key=lambda item: (item["iri"], item["rule"], item["types"]))
    return found[:MAX_REPORTED_SAME_AS]


def _infer(graph: Graph) -> tuple[Graph, dict[str, Any]]:
    import owlrl

    inferred = Graph()
    for triple in graph:
        inferred.add(triple)
    try:
        owlrl.DeductiveClosure(
            owlrl.OWLRL_Semantics,
            axiomatic_triples=False,
            datatype_axioms=False,
        ).expand(inferred)
    except Exception as exc:  # the reasoner is an external boundary
        raise SemanticError(
            "The OWL-RL reasoner could not close the semantic graph",
            hint="Run ontology validate and inspect the report.",
        ) from exc
    original = set(graph.triples((None, OWL.sameAs, None)))
    pairs: set[tuple[str, str]] = set()
    for left, right in inferred.subject_objects(OWL.sameAs):
        if left == right or not isinstance(left, URIRef) or not isinstance(right, URIRef):
            continue
        if (left, OWL.sameAs, right) in original:
            continue
        first, second = str(left), str(right)
        pairs.add((first, second) if first < second else (second, first))
    same_as = [{"from": left, "to": right} for left, right in sorted(pairs)]
    contradictions = _contradictions(inferred)
    info = {
        "consistent": not contradictions,
        "contradictions": contradictions,
        "inferred_same_as": same_as[:MAX_REPORTED_SAME_AS],
        "inferred_same_as_count": len(same_as),
        "inferred_triples": max(0, len(inferred) - len(graph)),
    }
    return inferred, info


def _read_validation_results(report: Graph) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for node in report.subjects(RDF.type, SH.ValidationResult):
        focus = report.value(node, SH.focusNode)
        path = report.value(node, SH.resultPath)
        value = report.value(node, SH.value)
        message = report.value(node, SH.resultMessage)
        shape = report.value(node, SH.sourceShape)
        constraint = report.value(node, SH.sourceConstraintComponent)
        severity = report.value(node, SH.resultSeverity)
        results.append(
            {
                "focus": str(focus) if focus is not None else None,
                "path": str(path) if path is not None else None,
                "value": str(value) if value is not None else None,
                "rule": str(shape) if shape is not None else None,
                "constraint": str(constraint) if constraint is not None else None,
                "severity": str(severity).rsplit("#", 1)[-1] if severity is not None else None,
                "message": str(message) if message is not None else None,
            }
        )
    results.sort(
        key=lambda item: (
            item["focus"] or "",
            item["path"] or "",
            item["rule"] or "",
            item["message"] or "",
            item["value"] or "",
        )
    )
    return results


def validate_conn(
    conn: sqlite3.Connection,
    owner: str,
    *,
    iri_base: str = DEFAULT_IRI_BASE,
    focus_sense_ids: Sequence[int] | None = None,
    include_occurrences: bool = False,
) -> dict[str, Any]:
    """Run the SHACL shapes and the OWL consistency check over one graph."""
    graph, built = build_graph(
        conn,
        owner,
        iri_base=iri_base,
        focus_sense_ids=focus_sense_ids,
        include_evidence=True,
        include_occurrences=include_occurrences,
    )
    from pyshacl import validate as shacl_validate

    try:
        conforms, report_graph, _ = shacl_validate(
            graph,
            shacl_graph=shapes_graph(),
            inference="none",
            advanced=False,
        )
    except Exception as exc:
        raise SemanticError(
            "The SHACL shapes could not be evaluated",
            hint="Run doctor and check the installed ontology files.",
        ) from exc
    shacl_results = _read_validation_results(report_graph)
    try:
        _, owl = _infer(graph)
    except SemanticError:
        owl = {
            "consistent": False,
            "contradictions": [],
            "inferred_same_as": [],
            "inferred_same_as_count": 0,
            "inferred_triples": 0,
            "error": "The reasoner could not close the graph.",
        }
    graph_errors = built["dangling"]
    consistent = bool(owl.get("consistent"))
    overall = bool(conforms and consistent and not graph_errors)
    return {
        "owner": owner,
        "conforms": overall,
        "shacl_conforms": bool(conforms),
        "shacl_result_count": len(shacl_results),
        "results": shacl_results[:MAX_REPORTED_RESULTS],
        "owl": owl,
        "dangling": graph_errors,
        "dangling_count": built["dangling_count"],
        "focused": built["focused"],
        "focus_sense_ids": sorted(int(value) for value in focus_sense_ids)
        if focus_sense_ids
        else None,
        "digest": built["digest"],
        "tbox_digest": TBOX_DIGEST,
        "shapes_digest": SHAPES_DIGEST,
        "triples": built["triples"],
        "abox_triples": built["abox_triples"],
    }


# ---------------------------------------------------------------------------
# SPARQL: a bounded, read-only, owner-scoped query.
# ---------------------------------------------------------------------------


def _walk(value: Any) -> Iterable[Any]:
    seen: set[int] = set()
    stack: list[Any] = [value]
    while stack:
        node = stack.pop()
        marker = id(node)
        if marker in seen:
            continue
        seen.add(marker)
        yield node
        if isinstance(node, (str, bytes, int, float, bool)) or node is None:
            continue
        if isinstance(node, Mapping):
            stack.extend(node.values())
            continue
        if isinstance(node, (list, tuple, set, frozenset)):
            stack.extend(node)
            continue
        attributes = getattr(node, "__dict__", None)
        if attributes:
            stack.extend(attributes.values())


def _prepare_query(query: Any) -> Any:
    if not isinstance(query, str):
        raise ValidationError("SPARQL query must be a string")
    if len(query) > MAX_QUERY_CHARS:
        raise ValidationError(
            "The SPARQL query is too long",
            hint=f"Use at most {MAX_QUERY_CHARS} characters.",
        )
    text = query.strip()
    if not text:
        raise ValidationError("A SPARQL query is required")
    if len(text.splitlines()) > MAX_QUERY_LINES:
        raise ValidationError(
            "The SPARQL query has too many lines",
            hint=f"Use at most {MAX_QUERY_LINES} lines.",
        )
    try:
        parsed = prepareQuery(text, initNs=_PREFIXES)
    except Exception as exc:
        raise ValidationError(
            "The SPARQL query could not be parsed: " + str(exc)[:200]
        ) from exc
    names = {
        str(node.name)
        for node in _walk(parsed.algebra)
        if getattr(node, "name", None) is not None
    }
    if "ServiceGraphPattern" in names:
        raise ValidationError(
            "SERVICE is refused: this query runs against one local graph",
            hint="Remove the SERVICE clause.",
        )
    if "DatasetClause" in names:
        raise ValidationError(
            "FROM and FROM NAMED are refused: the graph is already owner-scoped",
            hint="Remove the dataset clause.",
        )
    if "Builtin_REGEX" in names or "Builtin_REPLACE" in names:
        raise ValidationError(
            "REGEX and REPLACE are refused because the local engine has no linear-time regex bound",
            hint="Use CONTAINS or STRSTARTS for a bounded text filter.",
        )
    for node in _walk(parsed.algebra):
        if type(node).__name__ == "MulPath" and str(getattr(node, "mod", "")) in {
            "+",
            "*",
        }:
            raise ValidationError(
                "Unbounded property paths are refused",
                hint="Write the bounded hops as explicit triple patterns.",
            )
    patterns = 0
    for node in _walk(parsed.algebra):
        if str(getattr(node, "name", "")) == "BGP":
            patterns += len(getattr(node, "triples", []))
    if patterns > MAX_QUERY_PATTERNS:
        raise ValidationError(
            "The SPARQL query has too many triple patterns",
            hint=f"Use at most {MAX_QUERY_PATTERNS} patterns.",
        )
    algebra = str(getattr(parsed.algebra, "name", ""))
    if algebra not in {"SelectQuery", "AskQuery"}:
        raise ValidationError(
            "Only SELECT and ASK are supported; SPARQL Update is refused"
        )
    return parsed


def _result_limit(value: Any) -> int:
    if isinstance(value, bool):
        raise ValidationError("limit must be an integer")
    try:
        limit = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError("limit must be an integer") from exc
    if not 1 <= limit <= MAX_QUERY_ROWS:
        raise ValidationError(f"limit must be between 1 and {MAX_QUERY_ROWS}")
    return limit


def execute_query(
    graph: Graph,
    query: str,
    *,
    limit: int,
    infer: bool,
) -> dict[str, Any]:
    parsed = _prepare_query(query)
    warnings: list[dict[str, str]] = []
    contradictions: list[dict[str, Any]] = []
    query_graph = graph
    info: dict[str, Any] | None = None
    if infer:
        query_graph, info = _infer(graph)
        warnings = info["inferred_same_as"]
        contradictions = info["contradictions"]
    algebra = str(getattr(parsed.algebra, "name", ""))
    result = query_graph.query(parsed)
    base: dict[str, Any] = {
        "query": query,
        "inferred": bool(infer),
        "warnings": warnings,
        "contradictions": contradictions,
        "inferred_triples": int(info["inferred_triples"]) if info else 0,
    }
    if algebra == "AskQuery":
        answer = bool(getattr(result, "askAnswer", False))
        return {
            **base,
            "boolean": answer,
            "columns": ["boolean"],
            "rows": [{"boolean": "true" if answer else "false"}],
            "row_count": 1,
            "truncated": False,
        }
    variables = result.vars or []
    columns = [str(var) for var in variables]
    rows: list[dict[str, Any]] = []
    truncated = False
    for index, binding in enumerate(result):
        if index >= limit:
            truncated = True
            break
        row: dict[str, Any] = {}
        row_binding = cast(Any, binding)
        for var in variables:
            try:
                value = row_binding[var]
            except KeyError:
                value = None
            row[str(var)] = None if value is None else str(value)
        rows.append(row)
    return {
        **base,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": truncated,
    }


def _open_readonly(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _atomic_write(path: Path, text: str) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _run_worker(request: dict[str, Any]) -> dict[str, Any]:
    if request.get("action") != "sparql":
        raise ValidationError("Unsupported semantic worker action")
    path = Path(str(request["db_path"]))
    connection = _open_readonly(path)
    try:
        graph, built = build_graph(
            connection,
            str(request["owner"]),
            iri_base=str(request["iri_base"]),
            include_evidence=True,
            include_occurrences=bool(request.get("include_occurrences", True)),
        )
    finally:
        connection.close()
    result = execute_query(
        graph,
        str(request["query"]),
        limit=int(request["limit"]),
        infer=bool(request.get("infer", True)),
    )
    result["digest"] = built["digest"]
    result["tbox_digest"] = TBOX_DIGEST
    return result


def _worker_main() -> int:
    """The subprocess entry that bounds CPU time for the SPARQL surface."""
    try:
        request = json.load(sys.stdin)
        result_path = Path(str(request["result_path"]))
    except Exception:
        LOG.exception("semantic worker received an invalid request")
        return 1
    try:
        try:
            result = _run_worker(request)
            payload: dict[str, Any] = {"ok": True, "result": result}
        except AtwintologyError as exc:
            payload = {"ok": False, "error": exc.public()}
        except Exception:
            LOG.exception("semantic worker failed")
            payload = {
                "ok": False,
                "error": {
                    "code": "semantic_error",
                    "message": "The semantic graph could not be queried.",
                    "hint": "Run doctor and retry.",
                },
            }
        _atomic_write(result_path, json.dumps(payload, ensure_ascii=False))
    except Exception:
        LOG.exception("semantic worker could not write its result")
        return 1
    return 0


def run_query_subprocess(
    db_path: str | Path,
    owner: str,
    query: str,
    *,
    iri_base: str = DEFAULT_IRI_BASE,
    limit: int = DEFAULT_QUERY_LIMIT,
    infer: bool = True,
    timeout_s: float = QUERY_TIMEOUT_S,
) -> dict[str, Any]:
    """Run the SPARQL query in a separate process with a hard time limit."""
    _prepare_query(query)
    limit_value = _result_limit(limit)
    if not isinstance(infer, bool):
        raise ValidationError("infer must be a boolean")
    with tempfile.TemporaryDirectory(prefix="atwintology-semantic-") as directory:
        result_path = Path(directory) / "result.json"
        request = {
            "action": "sparql",
            "db_path": str(Path(db_path).resolve()),
            "owner": owner,
            "query": query,
            "iri_base": iri_base,
            "limit": limit_value,
            "infer": infer,
            "include_occurrences": True,
            "result_path": str(result_path),
        }
        environment = dict(os.environ)
        environment["PYTHONIOENCODING"] = "utf-8"
        source_root = str(Path(__file__).resolve().parents[1])
        existing_path = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = (
            source_root if not existing_path else source_root + os.pathsep + existing_path
        )
        command = [sys.executable, "-m", "atwintology.semantics"]
        options: dict[str, Any] = {
            "input": json.dumps(request, ensure_ascii=False),
            "text": True,
            "encoding": "utf-8",
            "capture_output": True,
            "timeout": timeout_s,
            "env": environment,
            "cwd": str(Path(db_path).resolve().parent),
            "check": False,
        }
        if os.name == "nt":
            options["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            # Fixed interpreter and module, no shell, request on stdin.
            completed = subprocess.run(command, **options)  # nosec B603
        except subprocess.TimeoutExpired as exc:
            raise QueryTimeout(
                "The SPARQL query did not finish within the time limit",
                hint="Write a smaller query. The SPARQL limits are in docs/LIMITS.md.",
            ) from exc
        if not result_path.is_file():
            LOG.warning(
                "semantic worker returned no envelope (exit %s): %s",
                completed.returncode,
                completed.stderr[-500:],
            )
            raise SemanticError(
                "The SPARQL worker did not return a result",
                hint="Run doctor and retry.",
            )
        try:
            payload = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SemanticError(
                "The SPARQL worker returned an unreadable result",
                hint="Run doctor and retry.",
            ) from exc
    if not payload.get("ok"):
        error = payload.get("error") or {}
        code = str(error.get("code", "semantic_error"))
        message = str(error.get("message", "The semantic operation failed."))
        hint = str(error.get("hint", ""))
        if code == "invalid_request":
            raise ValidationError(message, hint=hint)
        if code == "storage_error":
            raise StorageError(message, hint=hint)
        if code == "not_found":
            raise NotFoundError(message, hint=hint)
        if code == "query_timeout":
            raise QueryTimeout(message, hint=hint)
        raise SemanticError(message, hint=hint or "Run doctor and retry.")
    result = payload.get("result")
    if not isinstance(result, dict):
        raise SemanticError("The SPARQL worker returned no result payload")
    return result


# ---------------------------------------------------------------------------
# R2RML rendering (the interoperable address book).
# ---------------------------------------------------------------------------


def render_r2rml(iri_base: str = DEFAULT_IRI_BASE) -> str:
    """Serialize MAPPINGS as R2RML, deterministically, with no current time."""
    lines = [
        "# ATWINtology R2RML mapping.",
        "# Generated from atwintology.semantics.MAPPINGS; edit the mapping table, not this file.",
        "# Instance IRIs use the configured ATWINTOLOGY_IRI_BASE (this file uses the default).",
        "# The store keeps timestamps as UTC epoch milliseconds. The ATWINtology materializer",
        "# coerces columns declared xsd:dateTime to ISO 8601; a generic R2RML processor sees the",
        "# raw integer unless the mapping is deployed with an RML-FNML transform or a SQL view.",
        "@prefix rr: <http://www.w3.org/ns/r2rml#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
    ]
    for item in MAPPINGS:
        triples_map = URIRef(ONTOLOGY_NS + "map_" + item.name)
        lines.append("")
        lines.append(f"{triples_map.n3()} a rr:TriplesMap ;")
        body: list[str] = []
        table = Literal(item.table)
        body.append(f"    rr:logicalTable [ rr:tableName {table.n3()} ]")
        subject_parts = [f"rr:template {Literal(iri_base + item.template).n3()}"]
        for class_iri in item.classes:
            subject_parts.append(f"rr:class {class_iri.n3()}")
        body.append("    rr:subjectMap [ " + " ; ".join(subject_parts) + " ]")
        for edge in item.edges:
            predicate = edge.predicate.n3()
            if edge.column is not None:
                object_parts = [f"rr:column {Literal(edge.column.column).n3()}"]
                if edge.column.datatype is not None:
                    object_parts.append(f"rr:datatype {edge.column.datatype.n3()}")
                object_map = " ; ".join(object_parts)
            elif edge.reference is not None:
                parent = URIRef(ONTOLOGY_NS + "map_" + edge.reference.parent)
                object_parts = [f"rr:parentTriplesMap {parent.n3()}"]
                for child, parent_column in edge.reference.joins:
                    object_parts.append(
                        "rr:joinCondition [ rr:child "
                        + Literal(child).n3()
                        + " ; rr:parent "
                        + Literal(parent_column).n3()
                        + " ]"
                    )
                object_map = " ; ".join(object_parts)
            else:
                continue
            body.append(
                f"    rr:predicateObjectMap [ rr:predicate {predicate} ; "
                f"rr:objectMap [ {object_map} ] ]"
            )
        lines.append(" ;\n".join(body) + " .")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Description for people and MCP: classes, properties, rules and mappings.
# ---------------------------------------------------------------------------

_EXTERNAL_PROPERTIES: dict[URIRef, tuple[str, str, str]] = {
    RDFS.label: ("label", "datatype", "RDFS"),
    SCHEMA.inDefinedTermSet: ("in defined term set", "object", "schema.org"),
    SKOS.inScheme: ("in scheme", "object", "SKOS"),
    SKOS.prefLabel: ("preferred label", "datatype", "SKOS"),
    SKOS.definition: ("definition", "datatype", "SKOS"),
}

_REUSED_CLASSES: tuple[tuple[URIRef, str, str], ...] = (
    (SCHEMA.DefinedTermSet, "DefinedTermSet", "schema.org"),
    (SCHEMA.DefinedTerm, "DefinedTerm", "schema.org"),
    (SKOS.ConceptScheme, "ConceptScheme", "SKOS"),
    (SKOS.Concept, "Concept", "SKOS"),
    (PROV.Entity, "Entity", "PROV-O"),
)


def _local_name(iri: Any) -> str:
    text = str(iri)
    for separator in ("#", "/"):
        if separator in text:
            text = text.rsplit(separator, 1)[-1]
    return text or str(iri)


def _mapped_properties() -> dict[URIRef, list[dict[str, Any]]]:
    mapped: dict[URIRef, list[dict[str, Any]]] = {}
    for item in MAPPINGS:
        for edge in item.edges:
            entry: dict[str, Any]
            if edge.column is not None:
                entry = {
                    "map": item.name,
                    "table": item.table,
                    "column": edge.column.column,
                    "datatype": str(edge.column.datatype)
                    if edge.column.datatype is not None
                    else None,
                    "coerce": edge.column.coerce,
                }
            elif edge.reference is not None:
                entry = {
                    "map": item.name,
                    "table": item.table,
                    "parent": edge.reference.parent,
                    "joins": [list(pair) for pair in edge.reference.joins],
                }
            else:
                continue
            mapped.setdefault(edge.predicate, []).append(entry)
    return mapped


def _class_counts(conn: sqlite3.Connection, owner: str) -> dict[URIRef, int]:
    def scalar(sql: str, params: tuple[Any, ...] = ()) -> int:
        row = conn.execute(sql, params).fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0

    kinds = {
        str(row["kind"]): int(row["n"])
        for row in conn.execute(
            "SELECT kind, COUNT(*) AS n FROM lexicons WHERE owner_id = ? GROUP BY kind",
            (owner,),
        ).fetchall()
    }
    return {
        ATW.Owner: scalar("SELECT COUNT(*) FROM owners WHERE id = ?", (owner,)),
        ATW.Lexicon: kinds.get("human", 0) + kinds.get("agent", 0),
        ATW.HumanLexicon: kinds.get("human", 0),
        ATW.AgentLexicon: kinds.get("agent", 0),
        ATW.Term: scalar(
            "SELECT COUNT(*) FROM terms t JOIN lexicons l ON l.id = t.lexicon_id "
            "WHERE l.owner_id = ?",
            (owner,),
        ),
        ATW.Surface: scalar(
            "SELECT COUNT(*) FROM term_surfaces s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?",
            (owner,),
        ),
        ATW.Sense: scalar(
            "SELECT COUNT(*) FROM senses s JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?",
            (owner,),
        ),
        ATW.Definition: scalar(
            "SELECT COUNT(*) FROM sense_revisions r JOIN senses s ON s.id = r.sense_id "
            "JOIN terms t ON t.id = s.term_id JOIN lexicons l ON l.id = t.lexicon_id "
            "WHERE l.owner_id = ?",
            (owner,),
        ),
        ATW.Observation: scalar(
            "SELECT COUNT(*) FROM observations WHERE owner_id = ?", (owner,)
        ),
        ATW.Occurrence: scalar(
            "SELECT COUNT(*) FROM occurrences o JOIN observations b "
            "ON b.id = o.observation_id WHERE b.owner_id = ?",
            (owner,),
        ),
        ATW.Clarification: scalar(
            "SELECT COUNT(*) FROM clarifications WHERE owner_id = ?", (owner,)
        ),
        ATW.Relation: scalar(
            "SELECT COUNT(DISTINCT r.id) FROM sense_relations r "
            "JOIN senses s ON s.id = r.a_sense_id "
            "JOIN terms t ON t.id = s.term_id "
            "JOIN lexicons l ON l.id = t.lexicon_id WHERE l.owner_id = ?",
            (owner,),
        ),
        ATW.Approval: scalar(
            "SELECT COUNT(*) FROM sense_approvals WHERE owner_id = ?", (owner,)
        ),
        ATW.LanguageAct: scalar(
            "SELECT COUNT(*) FROM language_acts WHERE owner_id = ?", (owner,)
        ),
    }


def _shape_messages(graph: Graph, node: Any, seen: set[int] | None = None) -> set[str]:
    if seen is None:
        seen = set()
    marker = id(node)
    if marker in seen:
        return set()
    seen.add(marker)
    messages = {str(message) for message in graph.objects(node, SH.message)}
    for predicate in (
        SH.property,
        SH.sparql,
        SH.node,
        SH["or"],
        SH["and"],
        SH["xone"],
        SH["not"],
    ):
        for child in graph.objects(node, predicate):
            messages |= _shape_messages(graph, child, seen)
    return messages


def describe_conn(
    conn: sqlite3.Connection, owner: str, iri_base: str = DEFAULT_IRI_BASE
) -> dict[str, Any]:
    owner_row = conn.execute("SELECT id FROM owners WHERE id = ?", (owner,)).fetchone()
    if owner_row is None:
        raise NotFoundError("That owner has no lexicon store")
    tbox = tbox_graph()
    counts = _class_counts(conn, owner)
    mapped = _mapped_properties()
    mapped_classes: dict[URIRef, list[dict[str, str]]] = {}
    for item in MAPPINGS:
        for class_iri in item.classes:
            mapped_classes.setdefault(class_iri, []).append(
                {"map": item.name, "table": item.table}
            )
    classes: list[dict[str, Any]] = []
    for class_node in tbox.subjects(RDF.type, OWL.Class):
        if not isinstance(class_node, URIRef):
            continue
        class_label = tbox.value(class_node, RDFS.label)
        class_comment = tbox.value(class_node, RDFS.comment)
        classes.append(
            {
                "iri": str(class_node),
                "label": (
                    str(class_label)
                    if class_label is not None
                    else _local_name(class_node)
                ),
                "comment": str(class_comment) if class_comment is not None else None,
                "count": counts.get(class_node),
                "mapped_by": mapped_classes.get(class_node, []),
            }
        )
    classes.sort(key=lambda item: (item["label"].lower(), item["iri"]))
    reused_classes = [
        {"iri": str(iri), "label": label, "source": source}
        for iri, label, source in _REUSED_CLASSES
    ]
    properties: list[dict[str, Any]] = []
    declared: dict[URIRef, str] = {}
    for kind, rdf_type in (
        ("object", OWL.ObjectProperty),
        ("datatype", OWL.DatatypeProperty),
    ):
        for prop in tbox.subjects(RDF.type, rdf_type):
            if isinstance(prop, URIRef) and prop not in declared:
                declared[prop] = kind
    for prop, kind in declared.items():
        label = tbox.value(prop, RDFS.label)
        comment = tbox.value(prop, RDFS.comment)
        properties.append(
            {
                "iri": str(prop),
                "label": str(label) if label is not None else _local_name(prop),
                "comment": str(comment) if comment is not None else None,
                "kind": kind,
                "domain": sorted(
                    str(item) for item in tbox.objects(prop, RDFS.domain)
                ),
                "range": sorted(
                    str(item) for item in tbox.objects(prop, RDFS.range)
                ),
                "mapped_by": mapped.get(prop, []),
            }
        )
    for external_prop, (external_label, external_kind, external_source) in (
        _EXTERNAL_PROPERTIES.items()
    ):
        properties.append(
            {
                "iri": str(external_prop),
                "label": external_label,
                "comment": None,
                "kind": external_kind,
                "domain": [],
                "range": [],
                "source": external_source,
                "mapped_by": mapped.get(external_prop, []),
            }
        )
    properties.sort(key=lambda item: (item["label"].lower(), item["iri"]))
    shapes = shapes_graph()
    rules: list[dict[str, Any]] = []
    for shape in shapes.subjects(RDF.type, SH.NodeShape):
        if not isinstance(shape, URIRef):
            continue
        target = shapes.value(shape, SH.targetClass)
        messages = sorted(_shape_messages(shapes, shape))
        if messages:
            rules.append(
                {
                    "shape": str(shape),
                    "target": str(target) if target is not None else None,
                    "messages": messages,
                }
            )
    rules.sort(key=lambda item: item["shape"])
    mapping_text = render_r2rml(iri_base)
    return {
        "owner": owner,
        "vocabulary": ONTOLOGY_NS,
        "iri_base": iri_base,
        "classes": classes,
        "reused_classes": reused_classes,
        "properties": properties,
        "rules": rules,
        "namespaces": {key: str(value) for key, value in _PREFIXES.items()},
        "tbox_digest": TBOX_DIGEST,
        "shapes_digest": SHAPES_DIGEST,
        "mapping_digest": hashlib.sha256(mapping_text.encode("utf-8")).hexdigest(),
        "mapping_file": "atwintology/ontology/mappings.ttl",
        "materialization": (
            "An on-demand A-Box from SQLite through the mapping table; no graph "
            "store is written, and the hot lookup path still reads SQLite."
        ),
    }


# ---------------------------------------------------------------------------
# Service facade for the CLI, HTTP API, and MCP.
# ---------------------------------------------------------------------------


def _normalize_format(fmt: Any) -> tuple[str, str]:
    key = str(fmt or "turtle").strip().lower()
    formats = {
        "turtle": ("turtle", "text/turtle; charset=utf-8"),
        "ttl": ("turtle", "text/turtle; charset=utf-8"),
        "nt": ("nt", "application/n-triples; charset=utf-8"),
        "ntriples": ("nt", "application/n-triples; charset=utf-8"),
        "n-triples": ("nt", "application/n-triples; charset=utf-8"),
        "xml": ("xml", "application/rdf+xml; charset=utf-8"),
        "rdfxml": ("xml", "application/rdf+xml; charset=utf-8"),
        "rdf/xml": ("xml", "application/rdf+xml; charset=utf-8"),
        "jsonld": ("json-ld", "application/ld+json; charset=utf-8"),
        "json-ld": ("json-ld", "application/ld+json; charset=utf-8"),
    }
    resolved = formats.get(key)
    if resolved is None:
        raise ValidationError(
            "Unknown RDF serialization format",
            hint="Use turtle, nt, xml or json-ld.",
        )
    return resolved


class SemanticService:
    """Read-only semantic operations over one configured store."""

    available = True

    def __init__(self, config: Config, db: Database) -> None:
        self.config = config
        self.db = db
        self._slots = threading.BoundedSemaphore(2)

    @contextmanager
    def _slot(self) -> Iterator[None]:
        """Bound concurrent semantic work without blocking a write path."""
        if not self._slots.acquire(timeout=10.0):
            raise BusyError("The semantic layer is busy; retry shortly")
        try:
            yield
        finally:
            self._slots.release()

    @property
    def iri_base(self) -> str:
        return self.config.iri_base

    def graph(
        self,
        owner: str,
        *,
        focus_sense_ids: Sequence[int] | None = None,
        include_occurrences: bool = True,
    ) -> tuple[Graph, dict[str, Any]]:
        with self._slot(), self.db.read_transaction() as conn:
            return build_graph(
                conn,
                owner,
                iri_base=self.iri_base,
                focus_sense_ids=focus_sense_ids,
                include_evidence=True,
                include_occurrences=include_occurrences,
            )

    def validate(
        self,
        owner: str,
        *,
        focus_sense_ids: Sequence[int] | None = None,
        include_occurrences: bool = False,
    ) -> dict[str, Any]:
        with self._slot(), self.db.read_transaction() as conn:
            return validate_conn(
                conn,
                owner,
                iri_base=self.iri_base,
                focus_sense_ids=focus_sense_ids,
                include_occurrences=include_occurrences,
            )

    def export(
        self,
        owner: str,
        fmt: str = "turtle",
        *,
        include_occurrences: bool = True,
    ) -> dict[str, Any]:
        normalized, media_type = _normalize_format(fmt)
        with self._slot():
            with self.db.read_transaction() as conn:
                graph, report = build_graph(
                    conn,
                    owner,
                    iri_base=self.iri_base,
                    include_evidence=True,
                    include_occurrences=include_occurrences,
                )
            try:
                text = graph.serialize(format=normalized)
            except Exception as exc:
                raise ValidationError(
                    "The graph could not be serialized in that format",
                    hint="Use turtle, nt, xml or json-ld.",
                ) from exc
            if isinstance(text, bytes):
                text = text.decode("utf-8")
            return {
                "owner": owner,
                "format": normalized,
                "media_type": media_type,
                "text": text,
                "digest": report["digest"],
                "tbox_digest": TBOX_DIGEST,
                "triples": report["triples"],
                "abox_triples": report["abox_triples"],
                "includes_occurrences": report["includes_occurrences"],
            }

    def query(
        self,
        owner: str,
        query: str,
        *,
        limit: int = DEFAULT_QUERY_LIMIT,
        infer: bool = True,
    ) -> dict[str, Any]:
        with self._slot():
            return run_query_subprocess(
                self.db.path,
                owner,
                query,
                iri_base=self.iri_base,
                limit=limit,
                infer=infer,
            )

    def describe(self, owner: str) -> dict[str, Any]:
        with self._slot(), self.db.read_transaction() as conn:
            return describe_conn(conn, owner, self.iri_base)

    def mappings(self) -> str:
        return render_r2rml(self.iri_base)


if __name__ == "__main__":
    raise SystemExit(_worker_main())
