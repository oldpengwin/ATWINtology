"""Fixed, safe error labels for the service, CLI, and HTTP boundary."""

from __future__ import annotations


class AtwintologyError(Exception):
    code = "internal_error"
    status = 500
    hint = ""

    def __init__(self, message: str, *, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        if hint:
            self.hint = hint

    def public(self) -> dict[str, str]:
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


class StorageError(AtwintologyError):
    code = "storage_error"
    status = 500
    hint = "Check the data directory and run the doctor command."


class ConfigError(AtwintologyError):
    code = "configuration_error"
    status = 500
    hint = "Check the environment variables and run the doctor command."
