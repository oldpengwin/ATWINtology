"""Read-only MCP attachment for ATWINtology.

The adapter owns no lexicon rules. It binds one owner and one default lane,
authenticates the configured credential on every call, and delegates to the
same ``LexiconService`` and ``RetrievalService`` used by the CLI and HTTP API.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from .. import __version__
from ..app import Runtime, build_runtime
from ..config import load_config
from ..errors import AtwintologyError, AuthError, ForbiddenError, NotFoundError
from ..lexicon import Principal

LOG = logging.getLogger(__name__)

Scope = Literal["human", "agent", "collated"]
ActKind = Literal["propose", "challenge", "confirm", "defer", "clarify"]

READ_ONLY = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=False,
)


class ActTarget(BaseModel):
    """The addressed agent for a language-mesh act."""

    owner: Annotated[str | None, Field(default=None, max_length=64)] = None
    model: Annotated[str | None, Field(default=None, max_length=120)] = None
    client_id: Annotated[str | None, Field(default=None, max_length=128)] = None


@dataclass(frozen=True)
class McpSession:
    runtime: Runtime
    owner: str
    scope: str = "human"
    model: str | None = None
    token: str = field(default="", repr=False)
    auth_required: bool = False

    def principal(self) -> Principal | None:
        """Re-authenticate on every call so revocation matches the HTTP API."""
        if not self.token:
            if self.auth_required:
                raise ToolError(
                    "unauthorized: ATWINTOLOGY_MCP_TOKEN is required while the "
                    "ATWINtology API has a master token configured"
                )
            return None
        principal = self.runtime.service.authenticate(self.token, touch=False)
        if principal is None:
            raise ToolError("unauthorized: the MCP credential is invalid or revoked")
        if (
            principal is not None
            and not principal.is_master
            and principal.owner_id != self.owner
        ):
            raise ToolError("forbidden: this credential belongs to another owner")
        return principal


@dataclass(frozen=True)
class AtwinMcpTools:
    session: McpSession

    def _read_view(self, scope: str | None, model: str | None) -> tuple[str, str | None]:
        principal = self.session.principal()
        resolved_scope = scope or self.session.scope
        resolved_model = model if model is not None else self.session.model
        # Shared authorization decision: owner, credential, lane, and model.
        self.session.runtime.service.resolve_view(
            self.session.owner,
            resolved_scope,
            resolved_model,
            principal=principal,
        )
        return resolved_scope, resolved_model

    def lookup(self, term: str, scope: Scope | None = None, model: str | None = None) -> dict[str, Any]:
        resolved_scope, resolved_model = self._read_view(scope, model)
        try:
            data = self.session.runtime.retrieval.detail(
                self.session.owner,
                scope=resolved_scope,
                model=resolved_model,
                term=term,
            )
        except NotFoundError:
            return {
                "found": False,
                "owner": self.session.owner,
                "scope": resolved_scope,
                "model": resolved_model,
                "term": term,
            }
        return {
            **data,
            "found": True,
            "owner": self.session.owner,
            "scope": resolved_scope,
            "model": resolved_model,
        }

    def search(
        self,
        query: str,
        scope: Scope | None = None,
        model: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        resolved_scope, resolved_model = self._read_view(scope, model)
        return self.session.runtime.retrieval.search(
            self.session.owner,
            scope=resolved_scope,
            model=resolved_model,
            query=query,
            limit=limit,
            offset=offset,
        )

    def suggest(
        self,
        query: str,
        scope: Scope | None = None,
        model: str | None = None,
        limit: int = 5,
    ) -> dict[str, Any]:
        resolved_scope, resolved_model = self._read_view(scope, model)
        return self.session.runtime.retrieval.search(
            self.session.owner,
            scope=resolved_scope,
            model=resolved_model,
            query=query,
            limit=limit,
            offset=0,
        )

    def stats(self, scope: Scope | None = None, model: str | None = None) -> dict[str, Any]:
        resolved_scope, resolved_model = self._read_view(scope, model)
        overview = self.session.runtime.retrieval.overview(
            self.session.owner,
            scope=resolved_scope,
            model=resolved_model,
        )
        language = self.session.runtime.service.language_status(owner_id=self.session.owner)
        return {
            "owner": self.session.owner,
            "scope": resolved_scope,
            "model": resolved_model,
            "lexicon": overview,
            "language": language,
        }

    def validate(
        self,
        *,
        act: ActKind,
        term: str,
        sense_id: int | None = None,
        text: str | None = None,
        to: ActTarget | None = None,
        reply_to: str | None = None,
        request_key: str | None = None,
        client_id: str | None = None,
    ) -> dict[str, Any]:
        principal = self.session.principal()
        return self.session.runtime.service.validate_language_act(
            owner=self.session.owner,
            term=term,
            act=act,
            principal=principal,
            sense_id=sense_id,
            text=text,
            to=to.model_dump(exclude_none=True) if to is not None else None,
            reply_to=reply_to,
            request_key=request_key,
            client_id=client_id,
        )

    def describe(self) -> dict[str, Any]:
        self.session.principal()
        return self.session.runtime.semantics.describe(self.session.owner)

    def validate_ontology(self) -> dict[str, Any]:
        self.session.principal()
        return self.session.runtime.semantics.validate(
            self.session.owner, include_occurrences=False
        )

    def sparql(self, query: str, limit: int = 200, infer: bool = True) -> dict[str, Any]:
        self.session.principal()
        return self.session.runtime.semantics.query(
            self.session.owner,
            query,
            limit=limit,
            infer=infer,
        )


def _tool_error(exc: AtwintologyError) -> ToolError:
    hint = f" — {exc.hint}" if exc.hint else ""
    return ToolError(f"{exc.code}: {exc.message}{hint}")


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ToolError:
        raise
    except AtwintologyError as exc:
        raise _tool_error(exc) from exc


def _instructions(session: McpSession) -> str:
    lane = f"; default scope {session.scope!r}"
    if session.scope in {"agent", "collated"} and session.model:
        lane += f"; model {session.model!r}"
    return (
        "ATWINtology is a local, evolving lexicon. This is a read-only MCP attachment "
        f"bound to owner {session.owner!r}{lane}. "
        "It uses the same LexiconService, RetrievalService, owner checks, lane rules, "
        "and sync cursor as the HTTP API. It never accepts an owner from the model and "
        "never writes lexicon or language data. "
        "atwin_validate is a read-only grammar check for a language-mesh act: it checks "
        "the act kind, term and sense resolution, reply target, addressed owner, actor "
        "lane, and sync cursor without emitting an act or advancing the feed. "
        "atwin_describe, atwin_validate_ontology and atwin_sparql expose the semantic "
        "layer: the T-Box classes and properties, the SHACL rules, the R2RML mapping, "
        "the closed-world validation report, and bounded owner-scoped SELECT/ASK "
        "queries. They never write. atwin_sparql refuses SERVICE, FROM, SPARQL Update, "
        "REGEX/REPLACE, unbounded property paths, and has a 30-second, 1,000-row cap. "
        "The HTTP API and the host adapter remain the write path and enforcement point. "
        "Tool results are model-controlled and are not proof of recall or of a write."
    )


def build_server(session: McpSession) -> MCPServer:
    tools = AtwinMcpTools(session)
    server = MCPServer(
        name="atwintology",
        title="ATWINtology (read-only)",
        instructions=_instructions(session),
        version=__version__,
        log_level="WARNING",
    )

    @server.tool(
        name="atwin_lookup",
        title="Look up a term",
        description=(
            "Exact term lookup in the bound owner and lane. Returns found=false when "
            "the term is absent. Uses the same owner and lane rules as GET /api/v1/term."
        ),
        annotations=READ_ONLY,
    )
    def atwin_lookup(
        term: Annotated[str, Field(min_length=1, max_length=80)],
        scope: Scope | None = None,
        model: Annotated[str | None, Field(max_length=120)] = None,
    ) -> dict[str, Any]:
        return _call(tools.lookup, term, scope, model)

    @server.tool(
        name="atwin_search",
        title="Search the lexicon",
        description=(
            "Hybrid ranked search (exact, lexical, and vector) in the bound owner and "
            "lane. Returns scored term/sense items and supports limit/offset. Same "
            "ranking as GET /api/v1/terms with q."
        ),
        annotations=READ_ONLY,
    )
    def atwin_search(
        query: str,
        scope: Scope | None = None,
        model: Annotated[str | None, Field(max_length=120)] = None,
        limit: Annotated[int, Field(ge=1, le=200)] = 20,
        offset: Annotated[int, Field(ge=0, le=100_000)] = 0,
    ) -> dict[str, Any]:
        return _call(tools.search, query, scope, model, limit, offset)

    @server.tool(
        name="atwin_suggest",
        title="Suggest terms",
        description=(
            "Short ranked completion list for a query. Exact lookup is folded into the "
            "search ranking; returns the same evidence shape as atwin_search."
        ),
        annotations=READ_ONLY,
    )
    def atwin_suggest(
        query: str,
        scope: Scope | None = None,
        model: Annotated[str | None, Field(max_length=120)] = None,
        limit: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> dict[str, Any]:
        return _call(tools.suggest, query, scope, model, limit)

    @server.tool(
        name="atwin_stats",
        title="Lexicon and language stats",
        description=(
            "Owner-scoped corpus counts and coverage from the selected view, plus the "
            "owner's language-feed status. Does not return global or cross-owner totals."
        ),
        annotations=READ_ONLY,
    )
    def atwin_stats(
        scope: Scope | None = None,
        model: Annotated[str | None, Field(max_length=120)] = None,
    ) -> dict[str, Any]:
        return _call(tools.stats, scope, model)

    @server.tool(
        name="atwin_validate",
        title="Validate a language act",
        description=(
            "Read-only grammar check for a language-mesh act. Validates the act kind, "
            "term/sense resolution, reply target, addressed owner, actor lane, and the "
            "agent sync cursor using the same rules as POST /api/v1/language/act. It "
            "returns structured issues and never writes an act or advances the feed."
        ),
        annotations=READ_ONLY,
    )
    def atwin_validate(
        act: ActKind,
        term: Annotated[str, Field(min_length=1, max_length=80)],
        sense_id: Annotated[int | None, Field(ge=1)] = None,
        text: str | None = None,
        to: ActTarget | None = None,
        reply_to: Annotated[str | None, Field(max_length=64)] = None,
        request_key: Annotated[str | None, Field(max_length=128)] = None,
        client_id: Annotated[str | None, Field(max_length=128)] = None,
    ) -> dict[str, Any]:
        return _call(
            tools.validate,
            act=act,
            term=term,
            sense_id=sense_id,
            text=text,
            to=to,
            reply_to=reply_to,
            request_key=request_key,
            client_id=client_id,
        )

    @server.tool(
        name="atwin_describe",
        title="Describe the semantic schema",
        description=(
            "Describe the owner's semantic layer: the T-Box classes and properties, the "
            "reused SKOS/schema.org/PROV terms, SHACL rules, the R2RML mapping and the "
            "mapping table. Read-only; includes per-class counts from the store."
        ),
        annotations=READ_ONLY,
    )
    def atwin_describe() -> dict[str, Any]:
        return _call(tools.describe)

    @server.tool(
        name="atwin_validate_ontology",
        title="Validate the semantic graph",
        description=(
            "Run the SHACL shapes and the OWL consistency check over the owner's "
            "materialized graph. Returns conforms, rule results, inferred owl:sameAs "
            "warnings, contradictions and the graph digest. Read-only."
        ),
        annotations=READ_ONLY,
    )
    def atwin_validate_ontology() -> dict[str, Any]:
        return _call(tools.validate_ontology)

    @server.tool(
        name="atwin_sparql",
        title="Run a bounded SPARQL query",
        description=(
            "Run a read-only, owner-scoped SELECT or ASK query over the materialized "
            "semantic graph (T-Box plus A-Box). Refuses SPARQL Update, SERVICE, FROM, "
            "REGEX/REPLACE and unbounded property paths; caps at 30 seconds, 16,000 "
            "characters and 1,000 rows. Returns a truncated flag when the limit is hit."
        ),
        annotations=READ_ONLY,
    )
    def atwin_sparql(
        query: Annotated[str, Field(min_length=1, max_length=16_000)],
        limit: Annotated[int, Field(ge=1, le=1_000)] = 200,
        infer: bool = True,
    ) -> dict[str, Any]:
        return _call(tools.sparql, query, limit, infer)

    return server


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="atwintology-mcp",
        description=(
            "Read-only MCP attachment for one ATWINtology owner. The process reads "
            "the local lexicon directly; the bound owner and lane are fixed at startup."
        ),
        epilog=(
            "Examples:\n"
            "  atwintology-mcp --owner alice\n"
            "  ATWINTOLOGY_MCP_TOKEN=... atwintology-mcp --owner alice --scope collated\n"
            "  atwintology-mcp --owner alice --scope agent --model atlas-4b\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--owner", required=True, help="Owner whose lexicons this process may read.")
    parser.add_argument(
        "--scope",
        choices=("human", "agent", "collated"),
        default="human",
        help="Default read lane (default: human). Tools may request another lane.",
    )
    parser.add_argument("--model", default=None, help="Default agent model for agent/collated views.")
    parser.add_argument("--home", default=None, help="ATWINtology home directory (default: ATWINTOLOGY_HOME).")
    parser.add_argument("--version", action="version", version=f"atwintology-mcp {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, os.environ.get("ATWINTOLOGY_MCP_LOG", "WARNING").upper(), logging.WARNING),
        format="%(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    runtime: Runtime | None = None
    try:
        config = load_config(home=args.home)
        mcp_token = os.environ.get("ATWINTOLOGY_MCP_TOKEN", "").strip()
        runtime = build_runtime(config)
        if config.token and not mcp_token:
            raise AuthError(
                "ATWINTOLOGY_MCP_TOKEN is required while the API master token is set",
                hint="Pass the same bearer token or a scoped agent credential in ATWINTOLOGY_MCP_TOKEN.",
            )
        if mcp_token:
            principal = runtime.service.authenticate(mcp_token, touch=False)
            if principal is None:
                raise AuthError(
                    "The MCP credential is invalid or revoked",
                    hint="Provide a valid ATWINTOLOGY_MCP_TOKEN.",
                )
        else:
            principal = None
        if (
            principal is not None
            and not principal.is_master
            and principal.owner_id != args.owner
        ):
            raise ForbiddenError(
                "This credential belongs to another owner",
                hint="Start the process with the owner that owns the credential, or use a master token.",
            )
        runtime.service.resolve_view(
            args.owner,
            args.scope,
            args.model,
            principal=principal,
        )
        session = McpSession(
            runtime=runtime,
            owner=args.owner,
            scope=args.scope,
            model=args.model,
            token=mcp_token,
            auth_required=bool(config.token),
        )
        server = build_server(session)
        server.run(transport="stdio")
        return 0
    except AtwintologyError as exc:
        print(f"atwintology-mcp: {exc.code}: {exc.message}", file=sys.stderr)
        return 2
    except Exception:
        LOG.exception("MCP server startup failed")
        print("atwintology-mcp: startup failed", file=sys.stderr)
        return 2
    finally:
        if runtime is not None:
            runtime.close()
