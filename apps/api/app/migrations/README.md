# Migrations

One Alembic revision per issue. Revisions are numbered (`0001`, `0002`, ...) and the
filename carries the date: `versions/YYYYMMDD_NNNN_short_name.py`.

## The tenant rule

A table with a `tenant_id` column gets its row-level-security policy in the same
revision that creates it, through `app/migrations/rls.py`:

```python
op.create_table(
    "supplier",
    sa.Column("id", sa.Uuid(), nullable=False),
    sa.Column("tenant_id", sa.Uuid(), nullable=False),
    ...,
)
enable_tenant_rls(op, "supplier")


def downgrade() -> None:
    disable_tenant_rls(op, "supplier")
    op.drop_table("supplier")
```

Never write `ENABLE ROW LEVEL SECURITY` or `CREATE POLICY` by hand: one helper means
one policy shape, and a table cannot end up half protected. The policy compares
`tenant_id` against the transaction-local `app.tenant_id` that
`app.db.tenant.with_tenant` sets, and `FORCE ROW LEVEL SECURITY` applies it to the
table owner too.

A table that genuinely holds no tenant data (`tenant`, `app_user`, `alembic_version`)
is listed in `scripts/rls_exempt.txt`, which is the escape hatch the CI check in
issue 017 reads. Adding a line there is a decision to be argued for in the PR, not a
way to get past a failing check.

## Running them

Migrations and the seed script run before any tenant context exists, so they set
`ALLOW_UNSCOPED=1` to bypass the statement guard in `app/db/guard.py`. Nothing
serving a request may set it.

```sh
make migrate                       # alembic upgrade head
make migration name="add supplier" # autogenerate a revision
```
