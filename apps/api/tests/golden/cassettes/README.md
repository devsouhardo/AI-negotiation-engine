# AI cassettes

Provider tests and pull-request CI run with `AI_CASSETTES=replay`. A cassette
is stored under `<prompt name>/<case>.json` and is addressed by the SHA-256 of
the canonical rendered request (system text, blocks, schema, tier and limits;
never the model id). The provider writes `model: "<redacted>"` so recordings
never publish a configured model identifier.

Record or re-record a cassette by running its test with `AI_CASSETTES=record`
under Doppler, which supplies `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`,
`GOOGLE_SERVICE_ACCOUNT_JSON` and `AI_MODEL`:

```sh
cd apps/api
AI_CASSETTES=record doppler run -- uv run pytest tests/unit/test_provider.py -k ping
```

A cassette must be re-recorded whenever its prompt text, blocks or schema
change, because the request hash changes with them. Use `AI_CASSETTES=off`
only for live nightly evaluation. Never commit credentials, raw secrets, or a
model identifier in a cassette.
