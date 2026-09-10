from functools import lru_cache
from typing import Literal

from pydantic import PostgresDsn, SecretStr, ValidationError, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="forbid")

    DATABASE_URL: PostgresDsn
    DATABASE_URL_POOLED: PostgresDsn
    DATABASE_URL_TEST: PostgresDsn | None = None
    DATABASE_URL_TEST_POOLED: PostgresDsn | None = None

    AUTH_JWKS_URL: str
    AUTH_ISSUER: str
    AUTH_AUDIENCE: str | None = None

    STORAGE_ENDPOINT: str | None = None
    STORAGE_BUCKET: str | None = None
    STORAGE_ACCESS_KEY: SecretStr | None = None
    STORAGE_SECRET_KEY: SecretStr | None = None

    INBOUND_EMAIL_HMAC_SECRET: SecretStr | None = None
    INBOUND_EMAIL_DOMAIN: str | None = None

    MS_GRAPH_CLIENT_ID: str | None = None
    MS_GRAPH_CLIENT_SECRET: SecretStr | None = None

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
    AI_EMBED_DIMS: int | None = None
    AI_PRICING_JSON: str | None = None

    RESEND_API_KEY: SecretStr | None = None
    DIGEST_FROM: str | None = None

    SENTRY_DSN: str | None = None
    ENV: Literal["local", "staging", "production"]
    LOG_LEVEL: str = "INFO"

    APP_BASE_URL: str
    WEB_BASE_URL: str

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
