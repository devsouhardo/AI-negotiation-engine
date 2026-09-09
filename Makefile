# Developer interface. Targets become real as their owning issues land.

.PHONY: dev test e2e seed check lint api-install web-install install

dev:
	@echo "dev: not wired yet, see plan/issues"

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
