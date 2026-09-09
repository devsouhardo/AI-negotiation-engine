# Developer interface. Targets become real as their owning issues land.

.PHONY: dev dev-down dev-logs test e2e seed check lint api-install web-install install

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

test:
	@echo "test: not wired yet, see plan/issues"

e2e:
	@echo "e2e: not wired yet, see plan/issues"

seed:
	@echo "seed: not wired yet, see plan/issues"

check:
	@echo "check: not wired yet, see plan/issues"

lint:
	@echo "lint: not wired yet, see plan/issues"

api-install:
	@cd apps/api && uv sync

web-install:
	@pnpm install

install: api-install web-install
