# Continuous integration

Pull requests and pushes to `main` run the `ci` workflow. The required status
checks for `main` are:

- `ci / api`
- `ci / web`

The API job runs the API lint and type gates, applies the Alembic migrations,
and runs the API tests against PostgreSQL, transaction-mode pgbouncer, and
MinIO service containers. The web job runs the web checks and Vitest suite.

To reproduce a failure locally, install the API and web dependencies and run
the same Makefile targets:

```sh
uv sync --project apps/api --frozen
pnpm install --frozen-lockfile
make check-api
make test-api
make check-web
make test-web
```

The API job starts the official `minio/minio` image with `docker run` because
GitHub service containers cannot pass the compose command needed by that
image. The job installs `mc` and creates the `apron` and `apron-test` buckets
before running tests. API tests use local, non-secret service credentials; the
workflow does not require repository or environment credentials for pull
requests.

Golden tests use recorded cassettes in pull request CI. Re-recording those
cassettes will be documented by the later golden/evals issue.
