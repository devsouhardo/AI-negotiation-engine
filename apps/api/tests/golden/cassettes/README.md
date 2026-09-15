# AI cassettes

Provider tests and pull-request CI run with `AI_CASSETTES=replay`. A cassette
is stored under `<prompt name>/<case>.json` and is addressed by the SHA-256 of
the canonical rendered request. The provider writes `model: "<redacted>"` so
recordings never publish a configured model identifier.

To record a cassette, configure the normal Vertex credentials and settings,
then run the relevant test or evaluation with `AI_CASSETTES=record`. Use
`AI_CASSETTES=off` only for live nightly evaluation. Never commit credentials,
raw secrets, or a model identifier in a cassette.
