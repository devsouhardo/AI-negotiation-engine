# Writing guide for issue bodies

You are writing GitHub issue bodies for APRON. Each body is a complete prompt that a developer or an autonomous coding agent can execute with no other conversation context. Read, in this order, before writing anything:

1. `docs/ENGINEERING.md` (stack, layout, conventions, TDD rule, env vars). This is the shared contract. Do not contradict it.
2. `docs/solution-plan-v1.0.txt` (the product plan). Quote its rules where they apply.
3. `plan/issues.yaml`: your issue entries (id, title, epic, lane, milestone, priority, blocked_by, scope). The scope line is the intent; expand it, do not change it.
4. For any web issue, `docs/product-mock.html` is the reference for what the screen shows and which interactions exist. Describe the screen in words; do not paste the mock's code.

## Files you write

- One file per issue: `plan/issues/<id>.md` (for example `plan/issues/015.md`). Body only, no title, no frontmatter.
- One file per epic you own: `plan/issues/<epic>.md` (for example `plan/issues/E02.md`).
- Write only the files for the ids and epics assigned to you. Never touch other files.

The build script adds, automatically, at the top of every issue: lane, milestone, priority, epic link, blocked-by list, blocks list, read-first links; and at the bottom a collapsible block with the project rules. Do not write those yourself.

## Cross references

Refer to another issue by its spec id in double braces: `{{#042}}`. The build script replaces it with the real GitHub number. Use it whenever you say "the storage client from {{#042}}" or "extends the model from {{#037}}". Never write raw `#123` numbers.

## Issue body template (use these headings, in this order)

```
## Goal
One short paragraph. What exists when this is done and which plan rule or risk it serves.

## Context
Everything the implementer needs and cannot infer from the title. Include, as relevant:
- the plan rules that constrain this work, quoted or tightly paraphrased with the section number
- the tables, columns and enums involved, with types (Postgres types from ENGINEERING.md)
- the modules from earlier issues to call, by path (app/db/tenant.py with_tenant, app/ai/provider.py, ...)
- decisions already made that the implementer must not reopen
- the worked example from the plan or mock when there is one (the gloves case: 48.00 per box of 100 ex tax DAP vs 0.55 each inc 20% VAT EXW plus 30.00 freight per 1,000 lands at 0.480 vs 0.488)

## Deliverables
Bulleted list of files to create or change, with a phrase on what each contains. Paths follow the layout in ENGINEERING.md.

## Do
Concrete instructions. Function signatures where they matter. Names of endpoints, jobs, tables, settings.

## Don't
The specific mistakes this task invites. Every non-negotiable that applies here, stated for this task, not in general.

## Tests first
Written before implementation. Exact file paths under tests/, apps/web/src or the top-level e2e/ package, and named test cases, one line each, in the form:
- `tests/unit/test_normalize.py::test_gloves_example_lands_at_0_488`: normalize(...) returns Decimal("0.488") with assumptions == []
Every branch, every error path, and every rule named in Do gets a case. Money paths get a hypothesis property test. API routes get a 200, a 4xx for each failure mode, and a cross-tenant 404 case.

## Verify
Fenced shell block with the exact commands to run, then the expected output in one line each. Always include the focused test command and `make check`. For web issues include the Vitest and Playwright commands. For ops issues include the observable proof (a URL that returns 200, a screenshot path, a status page).

## Done when
- [ ] checklist, each item observable. Last item is always: PR merged with Verify output pasted.
```

## Epic body template

```
## Scope
Two or three sentences on what this group delivers and why one person can own it end to end.

## Order of work
Numbered list of the sub-issues in dependency order using {{#id}} references, one line each on what it unlocks.

## Shared decisions
Bullets for anything that applies to every sub-issue in the group (naming, a module boundary, a fixture set).

## Done when
- [ ] Every sub-issue closed
- [ ] The group's verification (one command or one journey) passes; name it.
```

## Quality bar

- Self-contained: an implementer reads only this issue plus ENGINEERING.md. If they would need another issue's body, put the needed fact here.
- Granular: one PR, one to two days of work. If a spec entry is too big, keep the id and title but make the Deliverables the minimal complete slice; do not invent extra issues.
- Concrete: real paths, real names, real types, real numbers. "Add validation" is not acceptable; "reject when units_per_pack <= 0 with 422 problem details type validation_error" is.
- Deterministic where the plan demands it. Any number that reaches a user comes from `app/rules/` or SQL, never from a model.
- TDD: the Tests first section must exist and be specific enough to write the test file from it.
- 350 to 800 words per issue. Density over length. No filler, no motivational prose.
- No em dashes anywhere. Use commas, periods or colons.
- Never write a specific LLM model id string. Say "the model configured by `AI_MODEL`".
- Never mention any AI assistant, and add no attribution.
- Plain Markdown. Headings exactly as in the template. Fenced code blocks for commands and signatures.

## Worked example: plan/issues/015.md

```
## Goal
A single, mandatory way to run tenant-scoped queries. `with_tenant()` opens an explicit transaction and sets `app.tenant_id` with `SET LOCAL`, so every row-level-security policy in the database sees the tenant. This is how the plan's rule "withTenant must establish tenant context inside an explicit transaction" (section 14) becomes code, and it is what makes RLS survive pgbouncer transaction pooling.

## Context
- RLS policies (added in {{#016}}) read `current_setting('app.tenant_id', true)::uuid`. `SET LOCAL` scopes the setting to the current transaction, which is the only scope that is safe under pgbouncer transaction pooling: a plain `SET` would leak to the next client that gets the pooled connection.
- The session factory and `Base` come from {{#004}} (`app/db/session.py`, `app/db/base.py`). `TenantMixin` adds `tenant_id: Mapped[uuid.UUID]`.
- `Principal(tenant_id, user_id, role)` is produced by the Clerk dependency in {{#014}}. This issue does not depend on it; it only needs a tenant id.
- Plan section 14: "All database access must be tenant- and permission-aware." Anything that queries a `TenantMixin` model outside this context manager is a bug, and this issue makes it an exception.

## Deliverables
- `apps/api/app/db/tenant.py`: `with_tenant(session, tenant_id)` async context manager and `tenant_session` FastAPI dependency.
- `apps/api/app/db/guard.py`: SQLAlchemy `before_cursor_execute` listener that raises `TenantContextMissing` when a statement touches a tenant table and no context is set.
- `apps/api/tests/api/test_tenant_context.py`, `apps/api/tests/unit/test_tenant_guard.py`.

## Do
- Signature: `async def with_tenant(session: AsyncSession, tenant_id: uuid.UUID) -> AsyncIterator[AsyncSession]` decorated with `@asynccontextmanager`. Inside: `async with session.begin():`, then `await session.execute(text("SET LOCAL app.tenant_id = :tid"), {"tid": str(tenant_id)})`, set a contextvar `current_tenant_id`, yield the session, clear the contextvar in `finally`.
- Nested calls with the same tenant id are allowed and reuse the outer transaction. A nested call with a different tenant id raises `TenantMismatch`.
- `tenant_session(principal: Principal = Depends(current_principal), session: AsyncSession = Depends(get_session))` yields inside `with_tenant(session, principal.tenant_id)`.
- The guard inspects the compiled statement's table names against `Base.metadata` tables that have a `tenant_id` column. If any matches and `current_tenant_id` is unset, raise `TenantContextMissing`. Migrations and the seed script set an `ALLOW_UNSCOPED=1` env flag to bypass the guard; document that in the module docstring.
- Log `tenant_id` into the structlog context for the duration of the block.

## Don't
- No `SET` without `LOCAL`. No setting the value through the connection URL options.
- Do not catch and swallow `TenantContextMissing`; it must surface as a 500 problem detail in dev and tests so it is found early.
- Do not add a tenant filter in Python queries as a substitute. RLS is the control; this module only provides context.
- Do not read the tenant id from a header or a query parameter. It comes from the principal only.

## Tests first
- `tests/unit/test_tenant_guard.py::test_query_on_tenant_table_without_context_raises`: selecting from `membership` outside `with_tenant` raises `TenantContextMissing`.
- `tests/unit/test_tenant_guard.py::test_query_on_non_tenant_table_without_context_ok`: selecting from `tenant` (no tenant_id column) outside context succeeds.
- `tests/api/test_tenant_context.py::test_set_local_visible_inside_block`: inside the block, `SELECT current_setting('app.tenant_id', true)` returns the tenant id.
- `tests/api/test_tenant_context.py::test_setting_cleared_after_block`: after the block, the same session returns an empty string.
- `tests/api/test_tenant_context.py::test_nested_same_tenant_reuses_transaction`: two nested blocks, one transaction, both see the setting.
- `tests/api/test_tenant_context.py::test_nested_different_tenant_raises`: raises `TenantMismatch`.
- `tests/api/test_tenant_context.py::test_dependency_uses_principal_tenant`: a route using `tenant_session` returns rows for the principal's tenant only.

## Verify
```sh
cd apps/api && uv run pytest tests/unit/test_tenant_guard.py tests/api/test_tenant_context.py -q
# expected: 7 passed
make check
# expected: ruff, mypy, check_rls all green
```

## Done when
- [ ] `with_tenant` is the only place `app.tenant_id` is set (grep shows one match)
- [ ] Guard raises on unscoped tenant-table access in tests
- [ ] All seven tests pass in CI
- [ ] PR merged with Verify output pasted
```
