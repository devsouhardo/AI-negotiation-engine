# Developer interface. Targets become real as their owning issues land.

.PHONY: dev dev-down dev-logs migrate migration test test-api test-web web e2e seed seed-staging check check-api check-web check-auth check-email-worker fmt lint api-install api-types web-install install email-worker-test email-worker-deploy

dev:
	@docker compose -f infra/docker-compose.yml up -d --wait; \
	status=$$?; \
	if [ "$$status" -eq 0 ]; then exit 0; fi; \
	ok=true; \
	for service in postgres pgbouncer minio; do \
		container=$$(docker compose -f infra/docker-compose.yml ps -q "$$service"); \
		health=$$(docker inspect --format '{{.State.Health.Status}}' "$$container" 2>/dev/null || true); \
		if [ "$$health" != "healthy" ]; then ok=false; fi; \
	done; \
	init_container=$$(docker compose -f infra/docker-compose.yml ps -q --all minio-init); \
	init_state=$$(docker inspect --format '{{.State.Status}}' "$$init_container" 2>/dev/null || true); \
	init_code=$$(docker inspect --format '{{.State.ExitCode}}' "$$init_container" 2>/dev/null || true); \
	if [ "$$ok" = true ] && [ "$$init_state" = exited ] && [ "$$init_code" = 0 ]; then \
		echo "dev: compose --wait reported the expected minio-init one-shot exit"; \
	else \
		exit "$$status"; \
	fi

dev-down:
	@docker compose -f infra/docker-compose.yml down

dev-logs:
	@docker compose -f infra/docker-compose.yml logs -f

migrate:
	cd apps/api && uv run alembic upgrade head

migration:
	@test -n "$(name)" || (echo "usage: make migration name=..." >&2; exit 1)
	cd apps/api && uv run alembic revision --autogenerate -m "$(name)"

test:
	@$(MAKE) test-api
	@$(MAKE) test-web
	@test -f apps/auth/package.json && pnpm -C apps/auth run test || echo "auth: skipped"
	@test -f infra/email-worker/package.json && $(MAKE) email-worker-test || echo "email-worker: skipped"

test-api:
	@cd apps/api && uv run pytest -q tests/unit tests/api tests/golden tests/security/test_retry_*.py tests/security/test_revocation.py tests/security/test_auth_denied_audit.py -W 'ignore:No path_separator found in configuration:DeprecationWarning' -W error::pytest.PytestUnraisableExceptionWarning -p no:cacheprovider --override-ini asyncio_default_fixture_loop_scope=session --override-ini asyncio_default_test_loop_scope=session --junitxml=report.xml

test-web:
	@pnpm -C apps/web run test

web:
	@pnpm -C apps/web run dev

api-types:
	@pnpm -C apps/web run gen:api

# The whole e2e/ suite against the running seeded stack (make dev, make seed). Outside
# Doppler (DOPPLER_PROJECT unset) it wraps itself in the dev config; CI exports the env.
e2e:
	@if [ -z "$${DOPPLER_PROJECT:-}" ] && [ -z "$${CI:-}" ]; then \
		doppler run --project apron --config dev -- pnpm e2e $(ARGS); \
	else \
		pnpm e2e $(ARGS); \
	fi

seed:
	@test -n "$(TENANT)" || (echo "usage: make seed TENANT=harbor-fresh [RESET=1]" >&2; exit 1)
	@test -f apps/auth/package.json && pnpm -C apps/auth seed || echo "seed: auth not present"
	@cd apps/api && uv run python scripts/seed.py --tenant "$(TENANT)" $(if $(RESET),--reset,)
	@# The e2e isolation flows sign in as Nordic Test Co's admin (apps/auth/scripts/seed.ts): an empty tenant.
	@cd apps/api && uv run python scripts/seed.py --tenant nordic-test --empty

# Run the API seed from the deployed staging compose project. The SSH connection and
# compose-file path are deliberately required: this repository has no staging host.
STAGING_SSH_PORT ?= 22
STAGING_TENANT ?= $(if $(TENANT),$(TENANT),harbor-fresh)

seed-staging:
	@test -n "$(STAGING_SSH_HOST)" || (echo "seed-staging: STAGING_SSH_HOST is required (no staging host is configured)" >&2; exit 1)
	@test -n "$(STAGING_SSH_USER)" || (echo "seed-staging: STAGING_SSH_USER is required" >&2; exit 1)
	@test -n "$(STAGING_COMPOSE_FILE)" || (echo "seed-staging: STAGING_COMPOSE_FILE is required (path on the staging host)" >&2; exit 1)
	@test -n "$(STAGING_TENANT)" || (echo "seed-staging: STAGING_TENANT is required" >&2; exit 1)
	@ssh -o BatchMode=yes -p "$(STAGING_SSH_PORT)" "$(STAGING_SSH_USER)@$(STAGING_SSH_HOST)" "docker compose -f $(STAGING_COMPOSE_FILE) run --rm api python scripts/seed.py --tenant $(STAGING_TENANT) $(if $(RESET),--reset,)"

check:
	@$(MAKE) check-api
	@$(MAKE) check-web
	@$(MAKE) check-auth
	@$(MAKE) check-email-worker
	@cd apps/api && uv run python ../../scripts/check_rls.py
	@cd apps/api && uv run python scripts/check_ai_imports.py
	@$(MAKE) lint

check-api:
	cd apps/api && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run mypy tests && uv run mypy scripts/check_api_coverage.py && uv run python scripts/check_api_coverage.py

check-web:
	@if [ -f apps/web/tsconfig.json ]; then pnpm -C apps/web run check && pnpm -C apps/web run check:api-types; else echo "web: skipped, no tsconfig yet"; fi

check-auth:
	@if [ -f apps/auth/tsconfig.json ]; then pnpm -C apps/auth run check; else echo "auth: skipped, no tsconfig yet"; fi

check-email-worker:
	@if [ -f infra/email-worker/tsconfig.json ]; then pnpm --dir=infra/email-worker run check; else echo "email-worker: skipped, no tsconfig yet"; fi

email-worker-test:
	pnpm --dir=infra/email-worker vitest run

email-worker-deploy:
	@test -n "$(ENV)" || (echo "usage: make email-worker-deploy ENV=staging|production" >&2; exit 1)
	pnpm --dir=infra/email-worker wrangler deploy --env $(ENV)

fmt:
	cd apps/api && uv run ruff format . && uv run ruff check --fix .

lint:
	@python3 scripts/lint/boundaries.py

api-install:
	@cd apps/api && uv sync

web-install:
	@pnpm install

install: api-install web-install
