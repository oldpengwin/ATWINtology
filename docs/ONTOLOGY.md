# Ontology and the semantic layer

ATWINtology has two layers, and the difference matters:

- **The store of record** is one SQLite file. It holds the observations, terms,
  senses, revisions, relations, approvals and language feed. Writes are
  transactional, the hot lookup path reads SQLite directly, and nothing is
  duplicated into another database.
- **The semantic layer** is the written account of what those records mean: an
  RDF T-Box with RDFS kinds and OWL rules, SHACL checks over the data,
  and an R2RML mapping from the tables back to the classes. It is materialized
  on demand, validated closed-world, and can be queried with SPARQL and exported
  as open-standard RDF.

This is the design in Martin Ristov's *Ontologies 101* and in the AWS Context
Ontology Accelerator (COA). It is not a metaphor layer added on top of the
product: the classes, properties, rules, checks and mappings are the product's
contract, and the implementation is in open-standard Turtle, RDFLib, OWL-RL,
pyshacl and R2RML.

## Source lineage

### Video 1 — *Ontologies 101: RDF, OWL, SHACL and the semantic layer*

Martin Ristov, <https://youtu.be/lbFjTa9NO3A>. The companion guide is
[ontologies-101.pdf](https://attachments.convertkitcdnn2.com/3020978/13f84564-cdf6-4ef0-932c-27c7397147b1/ontologies-101.pdf).

The normative picture, with the timestamps in the transcript:

- **Facts** are RDF triples with globally agreed names:
  "From RDF, names every system agrees on." (30:26)
- **Kinds** are RDFS:
  "From RDFS, the kinds of things" (30:29)
- **Richer rules** are OWL, and `owl:sameAs` is the rule to handle with care:
  "From Owl, richer conclusions as long as it handles same as with care." (30:34)
- **Checks** are SHACL:
  "From shackle data I can rely on or a clean report of what's broken." (30:38)
- **Mappings** connect the words to the tables:
  "And from the mappings where the data actually lives." (30:43)
- Inference and validation are different tools:
  "Shackle checks the data as it was stored and the reasoner works out what
  follows from it." (30:11–30:15)
- Grounded answers carry receipts:
  "Our answer came with receipts, which rule, which dates, which tables were
  used in deriving that same answer." (33:30–33:34)
- The reason to do any of this:
  "The machines are getting very good at guessing, but what our words mean, what
  we agree is true, nobody can guess that for us. We just have to write it
  down." (38:26–38:32)

The build order the guide demonstrates is: choose a real question; list the
words; reuse existing vocabularies; write RDF facts; add only the RDFS kinds and
OWL rules the question needs; add SHACL for the things the data must satisfy; then
map the classes to the tables where the data lives. ATWINtology's own design pass
followed that order: the people and word objects first, then the lane rule, then
only the OWL axioms the lexicon actually uses, then the SHACL shapes, then the
mapping.

### Video 2 — *Context Ontology Accelerator by AWS*

<https://youtu.be/vW82N1Jrt7o>. The source repository is
[aws/context-ontology-accelerator](https://github.com/aws/context-ontology-accelerator)
and the documentation is <https://aws.github.io/context-ontology-accelerator>.
This work read the repository at commit
`5d3d4a9df8890887e1edba36b4ae7630774968ba`, including `README.md`,
`external-docs/content/ontologies.md`, `rules.md`, `serve.md`,
`packages/ontology-engine/docs/ontology-data-model.md` and the MCP server.

The normative COA ideas adopted here:

- **Scan → Model → Serve.** Connect the data estate, model the shared meaning,
  then serve it to agents. COA serves through an MCP server (the video discusses
  it at 30:41–32:47).
- **Connect, do not copy.** "We don't mean... doing a copy of those data sources.
  We just want the pointers of where those things live." (06:45–06:50) The
  metadata is what is scanned; the data stays in the original source
  (08:08–08:14).
- **A steward owns the meaning.** AI-enriched metadata and inferred
  relationships are proposals; "a steward has to go through them later and
  approve them" (09:31–09:35). The steward can accept, deny or edit (10:07–10:12).
- **Open standards.** Ontologies are stored as OWL/Turtle, not a proprietary
  format (18:17–18:25).
- **Virtual knowledge graph.** "Nothing is copied... the actual queries are run
  against the places and data stores in which they are stored." (22:54–23:02)
  The T-Box is the shared ontology; the A-Box is reached through the mapping.
- **Rules and mappings.** SHACL is the validation language (15:18–15:39) and
  R2RML is the mapping language (22:03).
- **Governed metrics.** Where a governed metric exists, the question is resolved
  deterministically first, so the same question gets the same answer
  (23:07–23:45).

The COA repository also documents ontology versions, publish/deploy/rollback,
namespace isolation, RBAC, SHACL checks over query results, and SQL-first
resolver routing. Those are platform features above the shared substrate; the
local single-file product does not copy the cloud form of them. The
[deviations](#deliberate-deviations) section says exactly what differs and why.

## The five-part contract

| Part | Standard | ATWINtology implementation |
| --- | --- | --- |
| Facts | RDF 1.1 | `atw:` resources and triples, materialized from SQLite |
| Kinds | RDFS | `rdfs:subClassOf`, `rdfs:domain`, `rdfs:range`, labels and comments |
| Rules | OWL 2 RL | disjoint classes, `owl:hasValue` lane classes, inverse, functional, transitive and symmetric properties |
| Checks | SHACL | `src/atwintology/ontology/shapes.ttl`, twelve node shapes with named rule messages |
| Mapping | R2RML | `src/atwintology/semantics.py` mapping table and generated `mappings.ttl` |

The T-Box reuses the public vocabularies instead of inventing new concepts where
the public ones fit:

- `schema:DefinedTermSet` and `schema:DefinedTerm` for a lexicon and its terms,
  with `schema:inDefinedTermSet`.
- `skos:ConceptScheme`, `skos:Concept`, `skos:inScheme`, `skos:prefLabel` and
  `skos:definition` for meanings and their labels.
- `prov:Entity` as an upper type for the provenance-bearing `Definition` and
  `Observation` records.
- `atw:` only for the concepts the product actually adds: the human/agent lane
  distinction, revisions, approvals, occurrences, clarifications, typed
  relations and language acts.

The ontology is in [`atwintology.ttl`](../src/atwintology/ontology/atwintology.ttl);
the checks are in [`shapes.ttl`](../src/atwintology/ontology/shapes.ttl); the
mapping is in [`mappings.ttl`](../src/atwintology/ontology/mappings.ttl).

## The T-Box

`atwintology.ttl` declares fourteen classes:

`Owner`, `Lexicon`, `HumanLexicon`, `AgentLexicon`, `Term`, `Surface`, `Sense`,
`Definition`, `Observation`, `Occurrence`, `Clarification`, `Relation`,
`Approval`, `LanguageAct`.

The important axioms:

- `Owner`, `Lexicon`, `Term`, `Surface`, `Sense`, `Definition`, `Observation`,
  `Occurrence`, `Clarification`, `Relation`, `Approval` and `LanguageAct` are
  mutually disjoint in one `owl:AllDisjointClasses`. A row that is two of them
  is reported as an OWL contradiction; it is not repaired.
- `HumanLexicon` and `AgentLexicon` are subclasses of `Lexicon`, disjoint from
  each other, and each is `owl:equivalentClass` a restriction on `atw:kind`
  (`owl:hasValue "human"` and `owl:hasValue "agent"`). OWL-RL therefore derives
  the class from the mapped kind value. The mapping does not have to synthesize
  a class from a column, which R2RML cannot express.
- A `HumanLexicon` and an `AgentLexicon` are never the same resource. The same
  term has one `Term` resource per lane, not a shared mutable row.
- Revisions are immutable resources. `atw:currentRevision` and
  `atw:approvedRevision` are functional and name a `Definition`, not a string.
  `atw:supersedes` is transitive; `atw:supersededBy` is its inverse.
- `atw:equivalentTo` is a `Sense`-to-`Sense` relation chosen by a human, and it
  is deliberately **not** `owl:sameAs`. `atw:contrastsWith` is symmetric and
  also not a merge. The point is that two people can use the same spelling with
  two different meanings without the system collapsing their identities.
- `atw:hasSurface`/`atw:surfaceOf`, `atw:hasSense`/`atw:senseOf`,
  `atw:observedIn`/`atw:observation`, `atw:relates`, `atw:aboutTerm`,
  `atw:fromLexicon` and the other object properties have declared domains and
  ranges. The shapes check the values those declarations describe.
- `atw:validationDigest` and `atw:validationTriples` record the graph that a
  steward's approval covered. For a fresh approval they are required by SHACL;
  a migration-grandfathered human definition is the one allowed exception and
  carries the `migration` steward instead.
- Functional properties (including `atw:owner`, `atw:kind`, `atw:model`,
  `atw:normalizedForm`, `atw:stem`, `atw:currentRevision`, `atw:approvedRevision`,
  `atw:definitionText`, `atw:approvalOf`, `atw:approvesRevision`, `atw:aboutTerm`,
  `atw:fromLexicon`) are convenient to read and dangerous to over-infer. If two
  values are present, OWL-RL can infer `owl:sameAs` between them. ATWINtology
  reports those inferences in the validation report and never merges two
  resources on them. SHACL `sh:maxCount` checks catch the duplicate values as a
  record error. This is the "handle same as with care" rule in working form.

The semantic layer is intentionally small. It declares the relationships the
product uses, and it does not import a large upper ontology to justify them.

## The A-Box and the mapping

The A-Box is not stored. `build_graph` in
[`semantics.py`](../src/atwintology/semantics.py) does the following:

1. Select the owner's lexicons, terms, senses, revisions, observations,
   occurrences (optional), clarifications, relations, approvals and language
   acts. A focus-sense mode follows the term/sense/relation/clarification
   neighbourhood and falls back to the owner-wide graph if the closure does not
   settle within eight rounds.
2. Apply `MAPPINGS`: each SQL table or view has a subject template, optional
   classes, and a list of literal or foreign-key edges. A parent row's subject
   is looked up through a join index. A missing parent is counted as a dangling
   reference and returned in the report; it is never silently dropped.
3. Add the inverse edges that the mapping does not have to repeat, the
   `supersedes`/`supersededBy` chain over revisions, and the
   `equivalentTo`/`contrastsWith` axioms for each `Relation` row.
4. Merge the T-Box and compute the graph digest from the T-Box text plus the
   sorted A-Box N-Triples.

The subject IRIs use `ATWINTOLOGY_IRI_BASE` (default
`https://atwintology.example/id/`). The template segments are the table's
primary keys; they are percent-encoded, so an owner or surface with spaces or
non-ASCII text still produces a valid IRI. Lexicon IRIs look like
`.../lexicon/human%3Aalex`; the colon is encoded deliberately.

The R2RML file is generated from the same mapping table by
`render_r2rml` and the build has a test that compares the file byte-for-byte
with the generator. Editing the mapping means editing the Python table and
rebuilding the file; the mapping and the materializer cannot drift apart.

### Timestamps, a deliberate mapping deviation

SQLite stores times as UTC epoch milliseconds. The materializer declares
`xsd:dateTime` and converts the integer to an ISO 8601 literal. Pure R2RML has
no lexical transform, so a generic R2RML processor reading `mappings.ttl` would
see the raw integer. The file says this in its header. A portable deployment
would either add a SQL view that formats the timestamp or use an RML-FNML
transform; the mapping table already names the columns and the intended datatype,
so that change is contained. This is the one place where the generated R2RML is
less expressive than the materializer, and it is documented rather than hidden.

## The checks: SHACL

The shapes are closed-world checks over the materialized graph. They are not
replaced by the reasoner and the reasoner is not replaced by them. A clean
report says the data the mapping produced satisfies the shapes; a clean reasoner
says no declared disjointness or functional rule produced a contradiction.

The twelve shapes target the classes the mapping produces:

- `OwnerShape`, `LexiconShape`, `TermShape` and `SurfaceShape` check cardinality,
  ownership, non-empty labels and the human/agent model rule.
- `SenseShape` checks the conditional surface/defined shape (`sh:or`), the
  source vocabulary, confidence and usage, at most one current and one approved
  revision, and forbids a sense that is both equivalent to and contrasting with
  another sense in the same owner.
- `DefinitionShape` checks that a revision belongs to one sense, has non-empty
  text, a source from the controlled set, a confidence in range, and at most one
  evidence observation and one observation time. It also checks the inverse
  ownership: a definition that is a sense's current or approved revision must
  belong to that sense, and a sense's definition must match its current
  revision's text. Anchoring those checks on `Definition` means each revision is
  checked once and validation cost tracks the smaller revision set; the sense
  still carries the at-most-one property constraint that points at it.
- `ObservationShape` and `OccurrenceShape` check the evidence record: author,
  text, time, term, observation and optional sense.
- `ClarificationShape` checks two distinct senses, a question, a status and a
  resolution only when resolved. `RelationShape` checks two distinct senses, the
  two relation kinds, and that the sense-to-sense axiom agrees with the relation
  node.
- `ApprovalShape` checks the sense, the decision, the exact revision, the
  steward, the timestamp, the revision's ownership, the digest and triple count
  for a new approval, and the no-revision rule for a withdrawal.
- `LanguageActShape` checks the five act kinds, the grounded term, the optional
  sense and the source lane.

Every violation carries a human-readable rule message. The API returns the
report under `validation`; the CLI prints a summary by default and the whole
report with `--json`; the web Semantics view renders the first results and the
graph digest.

The validation result is the conjunction of:

1. SHACL `conforms` over the graph (with the current T-Box merged in),
2. the OWL-RL consistency check (no resource typed as two disjoint classes and no
   `owl:Nothing`),
3. no dangling mapping references, and
4. the validation report's deterministic digest.

`owl:sameAs` inferences are reported as warnings but do not fail the validation;
they are information about functional properties, not evidence that two
resources are the same. Two resources are never merged by them.

## Approval: the human steward

The lexicon already kept every revision; this release makes the *governed*
revision explicit. The model is:

- `sense_revisions` is an immutable history. A revision has a source
  (`manual`, `agent`, `import`, `llm`, or `surface` for the provisional carrier)
  and the observation, if any, that supported it.
- `senses.current_revision_id` is the latest revision. It moves when a new
  revision is written.
- `senses.approved_revision_id` is the revision a human approved. It does not
  move when an agent writes a new revision. `approved_at` and `approved_by`
  record the decision, and `sense_approvals` is the append-only log of every
  approval and withdrawal.
- A definition write — manual, imported, model-extracted or agent-authored —
  records provenance and remains a proposal. The write path does not run the
  reasoner. A human explicitly approves one revision; that approval is the
  decision with a receipt. This is the steward boundary in the reference: the
  person reviews and approves, and an agent's proposal never approves itself.
- An explicit `approve` names a sense and either the current revision or a
  specific older revision. Approving an older revision is the rollback path: it
  moves the governed pointer without pretending the later revision never
  happened. The later revision remains in the history and appears as a stale
  current revision.
- `withdraw` clears the approved pointer. It does not delete the revision or the
  approval log. A withdrawal event is emitted.
- Approval is limited to the owner in local mode or a human credential with
  owner authority. An agent credential is refused. A credential for another
  owner is refused.
- A new approval records the validation digest and triple count of the
  neighbourhood that was checked. A migrated human definition is grandfathered
  from the human lane with the note "Grandfathered from the human lane when
  approval became explicit." and the steward `migration`; it is the one shape
  exception. The original human words are not silently demoted when the schema
  changes.
- Every decision emits a language event (`sense.approved` or
  `sense.withdrawn`) on the human lane, with the sense, revision, approver, note
  and digest in the payload (the target lane is named when it differs from the
  human lane). The owner-wide feed carries the steward's decision to agents. The
  event is not a private side channel.

The word "approved" is what the adapter shows and what the API returns under
`approved_definition`. The current definition is still returned separately, so
an approved meaning and a newer unapproved revision can both be seen.

## Serve: SPARQL, export and MCP

The semantic surface is read-only and owner-scoped:

- `GET /api/v1/ontology?owner=...` describes the classes, properties, reused
  vocabularies, SHACL rules, mapping file and digests.
- `GET /api/v1/ontology/validate?owner=...` returns the SHACL report, OWL
  consistency, inferred `owl:sameAs` warnings, contradictions, dangling
  references and the graph digest.
- `GET /api/v1/ontology/export?owner=...&format=...` returns Turtle, N-Triples,
  RDF/XML or JSON-LD.
- `GET /api/v1/ontology/mappings?owner=...` returns the R2RML.
- `POST /api/v1/ontology/sparql` runs a SELECT or ASK query over the
  materialized graph.
- The MCP tools add `atwin_describe`, `atwin_validate_ontology` and
  `atwin_sparql` to the existing lookup, search, suggest, stats and
  language-act validation tools. They can read; none can write.
- The CLI equivalents are under `atwintology ontology ...`; approval is
  `atwintology approve|withdraw|approvals`.

The SPARQL surface is deliberately small. The worker rejects:

- anything that is not SELECT or ASK (SPARQL Update, CONSTRUCT, DESCRIBE);
- `SERVICE` and `FROM`/`FROM NAMED` (the graph is already one owner and the
  service never makes network requests);
- `REGEX` and `REPLACE` (the query engine's regex has no linear-time bound here;
  the product uses bounded `CONTAINS`/`STRSTARTS` instead);
- unbounded property paths (`+` or `*`), which are the easy way to turn a
  small query into a transitive closure over the whole store.

The limits are: 16,000 characters measured **before** trimming, 400 lines, 64
triple patterns, 1,000 rows (default 200), and a 30-second process timeout. A
query that exceeds its row limit returns the requested rows with
`"truncated": true`. The query runs in a child process with a read-only SQLite
connection and a hard timeout; a slow query cannot hold the API worker or the
hot write path. The child returns the digest of the graph it queried.

`owlrl` is used as the reasoner and `pyshacl` for the checks. They are real
libraries, not a bespoke rule engine. The products' own T-Box and shapes are
plain Turtle files with conventional vocabulary, so another tool can read them.

## Receipts and provenance

The reference's "receipts" idea is implemented at three points:

- **Revision receipt:** each definition row is immutable and carries its source,
  model, confidence, observation and timestamps. The `sense_revisions` row is
  evidence for the current and approved pointers.
- **Approval receipt:** the `sense_approvals` row names the sense, the exact
  revision, the decision, the steward, the time and the graph digest and triple
  count that were checked. The word-facing APIs return the approved revision and
  definition; the approval history is in `GET /api/v1/approvals`.
- **Query receipt:** the graph digest returned by `validate`/`export`/`query`
  is the SHA-256 of the T-Box plus the sorted A-Box N-Triples. It lets a caller
  compare what a query or a validation saw with what another process sees. The
  digest of a focus validation is the neighbourhood digest, not a claim about
  the whole owner; the report's `focused` and `focus_sense_ids` fields say so.

The graph digest is not a signature. It is a content hash for comparison and
reproducibility. The T-Box and shapes file digests are in the describe report;
the mapping file digest is computed from the mapping table plus the IRI base.
The package tests pin the mapping file to the generator and pin the MCP tool
schemas to golden fixtures.

## Deliberate deviations

The reference is the design; the local product has a narrower footprint. These
are the differences a reader should know:

1. **No graph store and no copy.** The A-Box is materialized from SQLite on
   demand. This is the COA "do not copy the data" principle, implemented with a
   virtual read instead of a cloud virtual knowledge graph. The graph is not
   persisted, indexed or versioned separately.
2. **SQLite is the store of record.** There is no triple store to back up or
   keep in sync. A change to the T-Box or shapes is a code change (and a release
   digest), not a publish/deploy/rollback operation in a cloud console. The
   local build has no managed ontology registry, no cloud namespaces and no
   per-namespace RBAC. It has per-owner stores, human/agent lane credentials,
   immutable revisions and an append-only approval log.
3. **T-Box plus lexicon records.** COA's T-Box is an ontology of a business
   domain; the A-Box is generally the business data reached by a virtual
   knowledge graph. ATWINtology's domain is the language layer itself, so its
   observations, occurrences, clarifications, approvals and language acts are
   classes in the T-Box. This is why the A-Box includes the evidence records;
   they are not imported from a separate data lake.
4. **Human-lane class inference.** `HumanLexicon` and `AgentLexicon` are OWL
   classes derived by `owl:hasValue`, not R2RML classes. This is a deliberate use
   of OWL for a column-dependent kind. The `atw:kind` value is mapped; the class
   is inferred. OWL-RL is therefore required for a query that asks for a lane
   class without opting out of inference.
5. **Timestamps.** Epoch milliseconds are coerced to `xsd:dateTime` by the
   materializer. A generic R2RML processor would see the raw integer; the
   mapping file states this. See the mapping section above.
6. **SHACL over the graph, not over query results.** COA validates query
   results because its VKG is virtual. ATWINtology materializes first and
   validates the graph, so a query's rows are already checked by the same
   materialization that validation used. The validation report is per owner (or
   per focus neighbourhood); this is how the workflow scopes it.
7. **No governed-metric SQL router.** The lexicon has no metric definitions that
   need a deterministic SQL path. SPARQL is read-only and bounded; the product
   has no LLM-driven query translation. The reference's governed-metric rule is
   therefore not copied because the thing it governs does not exist here.
8. **No independent graph namespaces.** Every resource is named in one `atw:`
   namespace with owner-scoped IRIs. The owner boundary is enforced by the store,
   the API and the MCP session; there is no second namespace layer.
9. **No separate ontology publish/rollback.** Revisions and approvals are
   immutable and the T-Box/shapes/mapping have digests. Moving the governed
   definition pointer is the rollback mechanism. Reverting the schema/bootstrap
   is a code/release operation. This is the local form of the reference's
   immutable ontology version; it is deliberately not a cloud deployment
   pipeline.
10. **The vectors are an index, not the meaning.** The definitions are the
    written RDF data. The embedding index still powers search, translation and
    the semantic plate, and it still updates from the same writes. A vector
    similarity is a retrieval signal, not an approved meaning. The approved
    pointer and the SHACL/OWL report are the governance record.

The deviations are constraints of the local single-owner product, not silent
substitutions. Where the product could use the real mechanism, it does: RDF,
RDFS, OWL-RL, SHACL, R2RML, pyshacl and MCP are used as the standard tools.

## Verification

The semantic layer is covered by tests that can fail:

- `tests/test_semantics.py` checks the T-Box parse and inference, the R2RML
  generator and file, SHACL conflicts, OWL `owl:sameAs` warnings and disjointness
  contradictions, the validation digest and read-only property, dangling
  mapping references, explicit occurrence/evidence scope, describe/export,
  SPARQL inference and owner scoping, query limits and unsafe-query refusals, and
  the process timeout.
- `tests/test_approval.py` checks proposal state, explicit approval, the exact
  revision binding, stale pointers after a later agent revision, rollback to an
  older revision, withdrawal, credential rules, the validation gate's rollback,
  provisional senses and a revision from another sense.
- `tests/test_semantics_api.py` exercises the HTTP routes, the 400 refusals, the
  422 validation report, owner scoping and the human/agent credential boundary.
- `tests/test_mcp.py` and `tests/test_mcp_stdio.py` pin the tool contract and
  the new semantic tools; both MCP SDK golden lines are maintained.
- `tests/test_db.py` checks the v4→v5 backfill and idempotency.
- `tests/test_semantics.py` trips the SPARQL bounds (length, lines, patterns,
  row, limit and timeout), and `tests/test_mcp.py` verifies the tools do not
  mutate the store.

Run the semantic tests with:

```sh
python -m pytest -q tests/test_semantics.py tests/test_approval.py tests/test_semantics_api.py
```

Run the whole suite with:

```sh
uv run --extra mcp --extra dev pytest -q
```

Semantic timings are reported with their hardware, store size and scope in the
release notes and benchmark record; a digest is a content identity, not a
latency claim.

## A worked receipt

On a fresh store:

```sh
atwintology init --owner alex
atwintology define safe "covered by tests and reversible" --owner alex --json
atwintology ontology validate --owner alex --json
atwintology ontology query --owner alex \
  --query "SELECT ?sense ?definition WHERE { ?sense a atw:Sense ; skos:definition ?definition }"
```

The define result carries the new sense id and no approval. The approve command
names the sense and returns the approval receipt with the revision id and
approval id. The validate result carries the SHACL/OWL report and a graph
digest. The query result carries the materialized rows, the number of inferred
triples and the same T-Box digest. On a store with two lanes, neither the
agent's revision nor the human's own manual definition is approved until a
person runs `atwintology approve --owner alex --sense-id N`. The approval
history is `atwintology approvals --owner alex --json`.

The same facts are visible in the browser's Semantics and word-ledger views: the
T-Box classes and mapping, the SHACL/OWL check (run on demand), the approved
definition and the exact revisions behind it.
