"""A synthetic lexicon used for first-run exploration and screenshots."""

from __future__ import annotations

from typing import Any

from .app import Runtime
from .errors import ConflictError
from .timeutil import now_ms

DAY_MS = 86_400_000

MAIN = [
    (
        32,
        "I want rigorous work on the lexicon before we ship. Review the wording first.",
        {
            "rigorous": "thorough",
            "review": "a second set of eyes on the change",
            "lexicon": "the working dictionary a person and their agents share",
            "ship": "put the change in front of real users",
        },
    ),
    (
        30,
        "We brief the team, then ship. Keep the scope tight.",
        {
            "brief": "a short handoff that states the goal and the boundary",
            "scope": "the part of the problem this pass is allowed to touch",
        },
    ),
    (
        28,
        "The timestamp token should keep the history of the word without repeating the word.",
        {
            "timestamp": "the recorded moment of an observation",
            "token": "a compact value that represents one recorded observation",
        },
    ),
    (
        26,
        "Rigorous means thorough and verifiable now. Add that to the review.",
        {"rigorous": "thorough and verifiable"},
    ),
    (
        24,
        "The scaffold needs a trace before the patch lands. Guard the handoff.",
        {
            "scaffold": "the wrapper that runs one agent step at a time",
            "trace": "the recorded path of a run",
            "patch": "a narrow change to existing code",
            "guard": "the check that stops a bad path",
            "handoff": "the state and evidence passed to the next worker",
        },
    ),
    (
        22,
        "Roaming is walking around without a fixed route, looking for an opening.",
        {
            "roaming": "walking around without a fixed route, looking for an opening"
        },
    ),
    (
        21,
        "Wandering is walking around without a fixed route, looking for an opening or a way out.",
        {
            "wandering": "walking around without a fixed route, looking for an opening or a way out"
        },
    ),
    (
        20,
        "A meandering thought circles a topic without landing on it.",
        {"meandering": "moving around a topic without committing to an answer"},
    ),
    (
        18,
        "The ontology is an explicit map of kinds and relations we agree to use.",
        {
            "ontology": "an explicit map of the kinds and relations a group agrees to use"
        },
    ),
    (
        17,
        "A pragmatics note: context changes what an utterance does. Implicature is what it suggests without saying.",
        {
            "pragmatics": "how context changes what an utterance does",
            "implicature": "what a sentence suggests without stating it",
        },
    ),
    (
        16,
        "Gabagoo the backlog: spawn twenty agents to clear one task.",
        {
            "gabagoo": "spawn twenty agents to clear one task",
            "backlog": "work that has accumulated without a decision",
        },
    ),
    (
        15,
        "Rigorous means thorough, verifiable, and repeatable.",
        {"rigorous": "thorough, verifiable, and repeatable"},
    ),
    (
        14,
        "The channel is noisy. Send the brief slowly, then check the trace.",
        {"channel": "the path a message travels through"},
    ),
    (
        13,
        "A drift in meaning is not a mistake if the move is recorded.",
        {"drift": "a slow change in meaning across uses"},
    ),
    (
        12,
        "A lantern is the one idea that makes the rest of the plan legible.",
        {"lantern": "the one idea that makes the rest of the plan legible"},
    ),
    (
        10,
        "Review the trace, then ship the guard. Keep the scope tight.",
        {},
    ),
    (
        9,
        "Noisy channel, short message. The timestamp token is the history.",
        {},
    ),
    (
        8,
        "A token is a compact value. A brief is not a summary of everything.",
        {},
    ),
    (
        7,
        "Gabagoo the review backlog before the next launch.",
        {},
    ),
    (
        6,
        "Rigorous review. Clear scope. Short handoff. Then ship.",
        {},
    ),
    (
        5,
        "The scaffold lost the guard; the trace shows where.",
        {},
    ),
    (
        4,
        "Gabagoo the backlog and keep the drift visible.",
        {},
    ),
    (
        3,
        "A timestamp token grows as the word keeps its history.",
        {},
    ),
    (
        2,
        "Review the lexicon, then ship.",
        {},
    ),
    (
        1,
        "Gabagoo the final backlog. The review comes first.",
        {},
    ),
]

AGENT_4B = [
    (
        27,
        "I will trace the scaffold and guard the handoff before the patch.",
        {
            "trace": "the recorded path of a run",
            "scaffold": "the wrapper that runs one agent step at a time",
            "guard": "the check that stops a bad path",
            "handoff": "the state and evidence passed to the next worker",
            "patch": "a narrow change to existing code",
        },
    ),
    (
        19,
        "The review needs the trace. I will keep the scope narrow.",
        {"scope": "the part of the problem this pass is allowed to touch"},
    ),
    (
        11,
        "I can gabagoo the review backlog.",
        {"gabagoo": "spawn twenty agents to clear one task"},
    ),
    (
        6,
        "I will hand off the review after the trace.",
        {},
    ),
    (
        2,
        "The guard is clear; ship after review.",
        {},
    ),
]

AGENT_9B = [
    (
        23,
        "A rigorous trace should name the guard and the review.",
        {
            "rigorous": "thorough, verifiable, and repeatable",
            "trace": "the recorded path of a run",
            "guard": "the check that stops a bad path",
            "review": "a second set of eyes on the change",
        },
    ),
    (
        8,
        "The brief is a lantern for the scope.",
        {
            "brief": "a short handoff that states the goal and the boundary",
            "lantern": "the one idea that makes the rest of the plan legible",
            "scope": "the part of the problem this pass is allowed to touch",
        },
    ),
    (
        3,
        "A scaffold without a guard is a lantern without a frame.",
        {},
    ),
]

PEER = [
    (
        29,
        "I need strict work before we ship. Send a second look.",
        {
            "strict": "thorough and verifiable",
            "second look": "a second set of eyes on the change",
            "ship": "put the change in front of real users",
        },
    ),
    (
        27,
        "Blorp the backlog: spawn twenty agents to clear one task.",
        {
            "blorp": "spawn twenty agents to clear one task",
            "backlog": "work that has accumulated without a decision",
        },
    ),
    (
        25,
        "The scope is tight. Review the trace.",
        {
            "scope": "the part of the problem this pass is allowed to touch",
            "trace": "the recorded path of a run",
            "review": "a second set of eyes on the change",
        },
    ),
    (
        22,
        "Blorp the backlog before the next launch.",
        {},
    ),
    (
        18,
        "Strict means thorough and verifiable.",
        {"strict": "thorough and verifiable"},
    ),
    (
        15,
        "A second look catches what the trace misses.",
        {},
    ),
    (
        12,
        "Blorp the review backlog.",
        {},
    ),
    (
        9,
        "I need strict work and a second look.",
        {},
    ),
    (
        6,
        "Blorp the final backlog.",
        {},
    ),
    (
        3,
        "Strict review, then ship.",
        {},
    ),
    (
        1,
        "Blorp the backlog and ship.",
        {},
    ),
]


def _owner_has_data(runtime: Runtime, owner: str) -> bool:
    row = runtime.service.db.connection().execute(
        "SELECT 1 FROM observations WHERE owner_id = ? LIMIT 1", (owner,)
    ).fetchone()
    return row is not None


def _delete_owner(runtime: Runtime, owner: str) -> None:
    with runtime.service.db.transaction():
        conn = runtime.service.db.connection()
        conn.execute(
            "DELETE FROM sense_fts WHERE lexicon_id IN "
            "(SELECT id FROM lexicons WHERE owner_id = ?)",
            (owner,),
        )
        conn.execute("DELETE FROM owners WHERE id = ?", (owner,))
        conn.execute("DELETE FROM meta WHERE key = ?", (f"demo_owner:{owner}",))
    runtime.service.clear_caches()


def _demo_owner_flag(runtime: Runtime, owner: str) -> bool:
    return runtime.service.db.meta_get(f"demo_owner:{owner}") == "1"


def _set_flag(runtime: Runtime, owner: str) -> None:
    with runtime.service.db.transaction():
        runtime.service.db.meta_set(f"demo_owner:{owner}", "1")


def _ensure_safe(runtime: Runtime, owner: str, reset: bool) -> None:
    exists = runtime.service.db.connection().execute(
        "SELECT 1 FROM owners WHERE id = ?", (owner,)
    ).fetchone()
    if exists is None:
        return
    if not _demo_owner_flag(runtime, owner):
        raise ConflictError(
            "Refusing to seed or reset an owner that is not marked as synthetic",
            hint="Choose another --owner or seed a fresh demo.",
        )
    if reset:
        return
    if _owner_has_data(runtime, owner):
        raise ConflictError(
            "This owner already has observations",
            hint="Use --reset to replace the synthetic demo, or choose another --owner.",
        )


def seed_demo(runtime: Runtime, *, owner: str = "demo", reset: bool = False) -> dict[str, Any]:
    owner = owner.strip().lower()
    peer = f"{owner}-peer"
    _ensure_safe(runtime, owner, reset)
    _ensure_safe(runtime, peer, reset)
    if reset:
        _delete_owner(runtime, owner)
        _delete_owner(runtime, peer)
    _set_flag(runtime, owner)
    _set_flag(runtime, peer)
    base = now_ms()
    service = runtime.service
    observations = 0
    for days_ago, text, definitions in MAIN:
        service.ingest(
            owner=owner,
            text=text,
            author_kind="human",
            author_name="Avery (synthetic)",
            role="user",
            source="demo",
            observed_at=base - days_ago * DAY_MS,
            definitions=[{"term": k, "definition": v} for k, v in definitions.items()],
            extract=False,
            metadata={"synthetic": True},
        )
        observations += 1
    for model, rows in (("atlas-4b", AGENT_4B), ("atlas-9b", AGENT_9B)):
        for days_ago, text, definitions in rows:
            service.ingest(
                owner=owner,
                text=text,
                author_kind="agent",
                author_name=f"{model} (synthetic)",
                model=model,
                role="assistant",
                source="demo",
                observed_at=base - days_ago * DAY_MS,
                definitions=[{"term": k, "definition": v} for k, v in definitions.items()],
                extract=False,
                metadata={"synthetic": True},
            )
            observations += 1
    for days_ago, text, definitions in PEER:
        service.ingest(
            owner=peer,
            text=text,
            author_kind="human",
            author_name="Rowan (synthetic)",
            role="user",
            source="demo",
            observed_at=base - days_ago * DAY_MS,
            definitions=[{"term": k, "definition": v} for k, v in definitions.items()],
            extract=False,
            metadata={"synthetic": True},
        )
        observations += 1
    # A small owner taxonomy so the grid's class overlay is visible on first run.
    # Dolphin and fish can sit close in meaning space while taking different
    # class paths.
    for term, definition in (
        ("dolphin", "an aquatic mammal"),
        ("fish", "an aquatic animal"),
        ("whale", "a large aquatic mammal"),
    ):
        service.define(
            owner=owner,
            term=term,
            definition=definition,
            source="manual",
            note="Synthetic demo taxonomy example.",
        )
    animal = runtime.taxonomy.create_class(
        owner, "Animal", description="Synthetic demo class."
    )
    mammal = runtime.taxonomy.create_class(owner, "Mammal", parent=animal["id"])
    runtime.taxonomy.create_class(owner, "Fish", parent=animal["id"])
    runtime.taxonomy.assign_term(owner, "dolphin", mammal["id"])
    runtime.taxonomy.assign_term(owner, "whale", mammal["id"])
    runtime.taxonomy.assign_term(owner, "fish", "Fish")
    with runtime.service.db.transaction():
        conn = runtime.service.db.connection()
        row = conn.execute("SELECT label FROM owners WHERE id = ?", (owner,)).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE owners SET label = ? WHERE id = ?",
                (f"{row['label']} (synthetic)", owner),
            )
        row = conn.execute("SELECT label FROM owners WHERE id = ?", (peer,)).fetchone()
        if row is not None:
            conn.execute(
                "UPDATE owners SET label = ? WHERE id = ?",
                (f"{row['label']} (synthetic)", peer),
            )
        runtime.service.db.bump_epoch()
    approved = False
    row = service.db.connection().execute(
        "SELECT s.id FROM senses s JOIN terms t ON t.id = s.term_id "
        "JOIN lexicons l ON l.id = t.lexicon_id "
        "WHERE l.owner_id = ? AND l.kind = 'human' AND t.norm = 'rigorous' "
        "AND s.current_revision_id IS NOT NULL AND s.approved_revision_id IS NULL "
        "ORDER BY s.id LIMIT 1",
        (owner,),
    ).fetchone()
    if row is not None:
        service.approve(
            owner=owner,
            sense_id=int(row["id"]),
            note="Synthetic demo: the steward approved this example.",
        )
        approved = True
    counts = service.status()["counts"]
    clarifications = service.list_clarifications(owner, status="open", limit=200)
    return {
        "owner": owner,
        "peer": peer,
        "observations": observations,
        "terms": counts["terms"],
        "senses": counts["senses"],
        "clarifications": len(clarifications),
        "approved": approved,
        "synthetic": True,
    }
