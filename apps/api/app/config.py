from functools import lru_cache
from typing import Literal

from pydantic import PostgresDsn, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DOCUMENT_EMBED_DIMS = 1024


class Settings(BaseSettings):
    # env_ignore_empty: Doppler keeps every name in every config, so an optional
    # setting arrives as an empty string when it is unset. Treat that as absent.
    model_config = SettingsConfigDict(env_file=".env", extra="forbid", env_ignore_empty=True)

    DATABASE_URL: PostgresDsn
    DATABASE_URL_POOLED: PostgresDsn
    # Alembic's own connection, when it must differ from DATABASE_URL (a DDL-
    # capable role such as apron_migrate, distinct from the NOSUPERUSER
    # NOBYPASSRLS runtime role DATABASE_URL points at). None (the default)
    # means "run migrations as DATABASE_URL", today's behavior everywhere this
    # is unset, including production (docs/runbooks/database.md already
    # points DATABASE_URL itself at apron_migrate there).
    DATABASE_URL_MIGRATE: PostgresDsn | None = None
    DATABASE_URL_TEST: PostgresDsn | None = None
    DATABASE_URL_TEST_POOLED: PostgresDsn | None = None
    # Test-harness-only equivalent of DATABASE_URL_MIGRATE: the URL the
    # session-scoped `engine` fixture uses for its own alembic upgrade/downgrade
    # bootstrapping, when it must differ from DATABASE_URL_TEST (which the
    # fixture's yielded AsyncEngine, and therefore every db/client fixture,
    # binds to). None (the default) means "migrate as DATABASE_URL_TEST",
    # today's behavior.
    DATABASE_URL_TEST_MIGRATE: PostgresDsn | None = None

    AUTH_JWKS_URL: str
    AUTH_ISSUER: str
    AUTH_AUDIENCE: str | None = None

    STORAGE_ENDPOINT: str | None = None
    STORAGE_BUCKET: str | None = None
    STORAGE_ACCESS_KEY: SecretStr | None = None
    STORAGE_SECRET_KEY: SecretStr | None = None

    INBOUND_EMAIL_HMAC_SECRET: SecretStr
    INBOUND_EMAIL_DOMAIN: str

    # Mailbox access goes through Nylas on its Shared Google App, so APRON holds
    # no Google or Microsoft OAuth client of its own for reading mail. See
    # docs/integrations/nylas.md.
    NYLAS_API_URI: str = "https://api.us.nylas.com"
    NYLAS_CLIENT_ID: str | None = None
    NYLAS_API_KEY: SecretStr | None = None
    NYLAS_ENABLED: bool = False

    GOOGLE_CLOUD_PROJECT: str | None = None
    GOOGLE_CLOUD_LOCATION: str | None = None
    GOOGLE_SERVICE_ACCOUNT_JSON: SecretStr | None = None
    AI_MODEL: str
    AI_MODEL_FAST: str | None = None
    AI_EMBED_MODEL: str | None = None
    AI_EMBED_DIMS: int = 1024
    AI_EMBED_BATCH: int = 100
    AI_PRICING_JSON: str | None = None
    # Deadline for one model call, retries included (#654): a call a request waits on
    # stays under the edge's 100 s proxy timeout; jobs may run long extractions.
    AI_REQUEST_TIMEOUT_SECONDS: float = 90
    AI_JOB_TIMEOUT_SECONDS: float = 300

    RESEND_API_KEY: SecretStr | None = None
    DIGEST_FROM: str | None = None

    # Shared secret for GET /metrics-lite when the caller is not on the Docker
    # network (see app/routers/metrics.py for the network-or-token check).
    METRICS_TOKEN: SecretStr | None = None

    SENTRY_DSN: str | None = None
    ENV: Literal["local", "staging", "production"]
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = ""

    APP_BASE_URL: str
    WEB_BASE_URL: str
    # Additional browser origin the CORS allowlist accepts besides WEB_BASE_URL
    # (issue 279): the staging web app's own origin, so a single API deployment
    # can serve both its own environment's web app and staging during rollout.
    # None (the default, and today's value everywhere this is unset) means "no
    # second origin": CORS allows WEB_BASE_URL only.
    WEB_STAGING_BASE_URL: str | None = None

    @model_validator(mode="after")
    def require_nylas_credentials_when_enabled(self) -> "Settings":
        if self.NYLAS_ENABLED and (self.NYLAS_CLIENT_ID is None or self.NYLAS_API_KEY is None):
            raise ValueError(
                "Missing required setting: NYLAS_CLIENT_ID and NYLAS_API_KEY are "
                "required when NYLAS_ENABLED is true"
            )
        return self

    @model_validator(mode="after")
    def require_local_test_database(self) -> "Settings":
        if self.ENV == "local" and self.DATABASE_URL_TEST is None:
            raise ValueError("Missing required setting: DATABASE_URL_TEST")
        return self

    @model_validator(mode="after")
    def require_embedding_configuration(self) -> "Settings":
        if self.AI_EMBED_DIMS != _DOCUMENT_EMBED_DIMS:
            raise ValueError(
                "AI_EMBED_DIMS must be 1024 to match document_chunk.embedding vector(1024)"
            )
        if self.AI_EMBED_BATCH <= 0:
            raise ValueError("AI_EMBED_BATCH must be a positive integer")
        return self


def _validation_messages(error: ValidationError) -> list[str]:
    messages: list[str] = []
    for item in error.errors():
        location = item.get("loc", ())
        name = str(location[0]) if location else "configuration"
        message = str(item.get("msg", "invalid value"))
        marker = "Missing required setting: "
        if marker in message:
            messages.append(message[message.index(marker) :])
        elif item.get("type") == "missing":
            messages.append(f"Missing required setting: {name}")
        else:
            messages.append(f"Invalid setting {name}: {message}")
    return messages


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    try:
        return Settings(**{})
    except ValidationError as error:
        raise RuntimeError("\n".join(_validation_messages(error))) from error
