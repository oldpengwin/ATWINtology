"""Fixed, safe error labels for the service, CLI, and HTTP boundary."""

from __future__ import annotations

from typing import Any


class AtwintologyError(Exception):
    code = "internal_error"
    status = 500
    hint = ""

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        if hint:
            self.hint = hint

    def public(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
        }


class ValidationError(AtwintologyError):
    code = "invalid_request"
    status = 400
    hint = "Check the request field and try again."


class NotFoundError(AtwintologyError):
    code = "not_found"
    status = 404
    hint = "List the available resources and use an existing identifier."


class ConflictError(AtwintologyError):
    code = "conflict"
    status = 409
    hint = "Reload the resource before changing it again."


class AuthError(AtwintologyError):
    code = "unauthorized"
    status = 401
    hint = "Send the configured bearer token in the Authorization header."


class ForbiddenError(AtwintologyError):
    code = "forbidden"
    status = 403
    hint = "Use the credential or lane that owns this resource."


class LanguageSyncRequired(AtwintologyError):
    code = "language_sync_required"
    status = 409
    hint = (
        "Call GET /api/v1/language/updates for your agent id, acknowledge the "
        "returned cursor, then retry the write."
    )

    def __init__(
        self,
        *,
        cursor: int,
        latest_cursor: int,
        max_lag: int,
        client_id: str,
    ) -> None:
        self.cursor = int(cursor)
        self.latest_cursor = int(latest_cursor)
        self.max_lag = int(max_lag)
        self.client_id = str(client_id)
        super().__init__(
            "This agent is behind the shared language feed; sync before writing"
        )

    def public(self) -> dict[str, Any]:
        payload: dict[str, Any] = super().public()
        payload.update(
            {
                "cursor": self.cursor,
                "latest_cursor": self.latest_cursor,
                "max_lag": self.max_lag,
                "client_id": self.client_id,
            }
        )
        return payload


class TermContention(AtwintologyError):
    code = "term_contention"
    status = 409

    def __init__(
        self,
        *,
        term: str,
        retry_after_seconds: int,
        locked_until: int,
        lead_model: str | None = None,
    ) -> None:
        self.term = term
        self.retry_after_seconds = max(1, int(retry_after_seconds))
        self.locked_until = int(locked_until)
        self.lead_model = lead_model
        hint = (
            f"Retry after {self.retry_after_seconds}s; repeated agent revisions or "
            "challenges on this term triggered a cooldown."
        )
        if lead_model:
            hint += f" The lead lane {lead_model!r} or a human can resolve it."
        super().__init__(
            "This term is changing too fast; the definition is locked for a cooldown",
            hint=hint,
        )

    def public(self) -> dict[str, Any]:
        payload = super().public()
        payload.update(
            {
                "term": self.term,
                "retry_after_seconds": self.retry_after_seconds,
                "locked_until": self.locked_until,
                "lead_model": self.lead_model,
            }
        )
        return payload


class PayloadTooLarge(AtwintologyError):
    code = "payload_too_large"
    status = 413
    hint = "Send a smaller request or split it into a batch."


class ProviderUnavailable(AtwintologyError):
    code = "provider_unavailable"
    status = 503
    hint = "Start the configured local model service or change the provider."


class ModelOutputError(AtwintologyError):
    code = "model_output_invalid"
    status = 502
    hint = "The local model did not return the requested JSON. Retry or use explicit definitions."


class StorageBusy(AtwintologyError):
    code = "storage_busy"
    status = 503
    hint = "Another process is writing. Retry the same request once."


class BusyError(AtwintologyError):
    code = "busy"
    status = 503
    hint = "Retry the same request shortly."


class LeaseLost(AtwintologyError):
    code = "lease_lost"
    status = 409
    hint = "Another worker owns this item; do not write until it is reclaimed."


class StorageError(AtwintologyError):
    code = "storage_error"
    status = 500
    hint = "Check the data directory and run the doctor command."


class ValidationFailedError(AtwintologyError):
    code = "validation_failed"
    status = 422
    hint = "Fix the records listed in the validation report and retry."

    def __init__(self, report: dict[str, Any]) -> None:
        self.report = report
        super().__init__("The data does not conform to the shapes; the change was not made")

    def public(self) -> dict[str, Any]:
        payload = super().public()
        payload["validation"] = self.report
        return payload


class QueryTimeout(AtwintologyError):
    code = "query_timeout"
    status = 504
    hint = "Write a smaller query. The SPARQL limits are in docs/LIMITS.md."


class SemanticError(AtwintologyError):
    code = "semantic_error"
    status = 500
    hint = "Run doctor; the semantic graph could not be built or queried."


class SemanticUnavailable(AtwintologyError):
    code = "semantic_unavailable"
    status = 503
    hint = "Install the semantic extra or enable ATWINTOLOGY_SEMANTICS."


class ConfigError(AtwintologyError):
    code = "configuration_error"
    status = 500
    hint = "Check the environment variables and run the doctor command."
