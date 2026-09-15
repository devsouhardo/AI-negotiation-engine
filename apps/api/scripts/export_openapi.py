"""Export the deterministic OpenAPI document without starting a server."""

import json
import os
import sys
from pathlib import Path

api_root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(api_root))

from app.config import Settings  # noqa: E402, I001


_DUMMY_SETTINGS = {
    "DATABASE_URL": "postgresql://apron:apron@localhost:5432/apron",
    "DATABASE_URL_POOLED": "postgresql://apron:apron@localhost:6432/apron",
    "DATABASE_URL_TEST": "postgresql://apron:apron@localhost:5432/apron_test",
    "AUTH_JWKS_URL": "http://auth.example.test/.well-known/jwks.json",
    "AUTH_ISSUER": "http://auth.example.test",
    "AUTH_AUDIENCE": "http://api.example.test",
    "INBOUND_EMAIL_HMAC_SECRET": "export-inbound-email-secret",
    "INBOUND_EMAIL_DOMAIN": "ingest.example.test",
    "AI_MODEL": "export-model",
    "ENV": "local",
    "APP_BASE_URL": "http://localhost:8000",
    "WEB_BASE_URL": "http://localhost:5173",
}


def main() -> None:
    os.environ.update(_DUMMY_SETTINGS)
    from app.main import create_app  # noqa: PLC0415

    settings = Settings(_env_file=None, **_DUMMY_SETTINGS)
    document = create_app(settings).openapi()
    print(json.dumps(document, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
