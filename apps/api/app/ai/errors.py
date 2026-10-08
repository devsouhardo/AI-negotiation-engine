"""Errors raised by the structured model gateway."""


class ProviderError(RuntimeError):
    """Base class for errors that are safe to expose from the provider boundary."""

    status = "error"


class ModelUnavailable(ProviderError):  # noqa: N818 -- public provider error name
    """The model service could not complete the request."""


class ModelTimeout(ProviderError):  # noqa: N818 -- public provider error name
    """The model call, retries included, outlasted its deadline."""


class ModelRefused(ProviderError):  # noqa: N818 -- public provider error name
    """The model refused a request for safety or policy reasons."""

    status = "blocked"


class SchemaMismatch(ProviderError):  # noqa: N818 -- public provider error name
    """The model did not return the requested structured schema."""


class CassetteMissing(ProviderError):  # noqa: N818 -- public provider error name
    """Replay mode could not find a cassette for a rendered request."""


__all__ = [
    "CassetteMissing",
    "ModelRefused",
    "ModelTimeout",
    "ModelUnavailable",
    "ProviderError",
    "SchemaMismatch",
]
