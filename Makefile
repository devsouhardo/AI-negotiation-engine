# Developer interface. Every target tolerates parts that do not exist yet and says so.
SHELL := /bin/bash
API := apps/api
WEB := apps/web

.PHONY: dev down status logs check test e2e seed lint

dev:            ## start compose infra, api, worker and web in one tmux session
	@scripts/dev-local.sh up

down:
	@scripts/dev-local.sh down

status:
	@scripts/dev-local.sh status

logs:
	@scripts/dev-local.sh logs

lint:           ## custom lints that encode the golden rules
	@python3 scripts/lint/boundaries.py

check: lint     ## ruff, mypy, tsc, eslint, check_rls, custom lints
	@if [ -f $(API)/pyproject.toml ]; then \
		(cd $(API) && uv run ruff check . && uv run ruff format --check . && uv run mypy app); \
		if [ -f $(API)/scripts/check_rls.py ]; then (cd $(API) && uv run python scripts/check_rls.py); else echo "check_rls.py not present yet (issue 017)"; fi; \
	else echo "apps/api not present yet (issue 001)"; fi
	@if [ -f $(WEB)/package.json ]; then (cd $(WEB) && pnpm tsc --noEmit && pnpm eslint .); else echo "apps/web not present yet (issue 007)"; fi

test:           ## api unit + api + rls, web vitest
	@if [ -f $(API)/pyproject.toml ]; then (cd $(API) && uv run pytest tests/unit tests/api -q && uv run pytest tests/rls -q); else echo "apps/api not present yet (issue 001)"; fi
	@if [ -f $(WEB)/package.json ]; then (cd $(WEB) && pnpm vitest run); else echo "apps/web not present yet (issue 007)"; fi

e2e:            ## playwright against the seeded dev stack
	@if [ -d $(WEB)/e2e ]; then (cd $(WEB) && pnpm exec playwright test); else echo "apps/web/e2e not present yet (issue 143)"; fi

seed:           ## load the Harbor Fresh Foods dataset (TENANT=<slug>)
	@if [ -f $(API)/scripts/seed.py ]; then (cd $(API) && uv run python scripts/seed.py --tenant $${TENANT:-harbor-fresh}); else echo "seed.py not present yet (issue 041)"; fi
