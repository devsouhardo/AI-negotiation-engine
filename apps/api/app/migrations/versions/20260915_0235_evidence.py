"""Create evidence and evidence_link with tenant RLS and delete-guard triggers.

Every recommendation and supplier-facing claim links to evidence rows
(CLAUDE.md golden rule 5). This is the foundation for that guarantee: a
generic delete-guard trigger is installed on every existing evidence source
table (price_observation, quote_line, invoice_line, contract_constraint,
document_chunk) so a source row with evidence attached can never be deleted
out from under its citations, cascaded or otherwise -- the audit trail never
silently orphans.
"""

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from app.migrations.rls import disable_tenant_rls, enable_tenant_rls
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0235_evidence"
down_revision: str | None = "0217_document_message_id_unique"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_EVIDENCE_SOURCE_TABLES = (
    "price_observation",
    "quote_line",
    "invoice_line",
    "contract_constraint",
    "document_chunk",
)


def upgrade() -> None:
    op.create_table(
        "evidence",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source_type", sa.Text(), nullable=False),
        sa.Column("source_id", sa.Uuid(), nullable=False),
        sa.Column("quoted_text", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=True),
        sa.Column("span", postgresql.JSONB(), nullable=True),
        sa.Column("document_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "source_type IN ('price_observation', 'quote_line', 'invoice_line', "
            "'contract_constraint', 'document_chunk')",
            name="ck_evidence_valid_source_type",
        ),
        sa.CheckConstraint("page IS NULL OR page > 0", name="ck_evidence_page_positive"),
        sa.CheckConstraint(
            "length(btrim(quoted_text)) > 0", name="ck_evidence_quoted_text_not_blank"
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenant.id"], name="fk_evidence_tenant_id_tenant"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["document.id"], name="fk_evidence_document_id_document"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_evidence"),
    )
    op.create_index("ix_evidence_tenant_id", "evidence", ["tenant_id"])
    op.create_index(
        "ix_evidence_tenant_source", "evidence", ["tenant_id", "source_type", "source_id"]
    )
    enable_tenant_rls(op, "evidence")

    op.create_table(
        "evidence_link",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "subject_type IN ('opportunity', 'claim', 'savings_event', 'negotiation_message')",
            name="ck_evidence_link_valid_subject_type",
        ),
        sa.CheckConstraint(
            "role IN ('baseline', 'quote', 'contract', 'assumption', 'calc')",
            name="ck_evidence_link_valid_role",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id"], ["tenant.id"], name="fk_evidence_link_tenant_id_tenant"
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["evidence.id"],
            name="fk_evidence_link_evidence_id_evidence",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_evidence_link"),
        sa.UniqueConstraint(
            "tenant_id",
            "subject_type",
            "subject_id",
            "evidence_id",
            "role",
            name="uq_evidence_link_subject_evidence_role",
        ),
    )
    op.create_index("ix_evidence_link_tenant_id", "evidence_link", ["tenant_id"])
    op.create_index(
        "ix_evidence_link_tenant_subject",
        "evidence_link",
        ["tenant_id", "subject_type", "subject_id"],
    )
    enable_tenant_rls(op, "evidence_link")

    # New tables created by the migration role are not automatically visible to
    # apron_app: 0189's ALTER DEFAULT PRIVILEGES only covers objects created by
    # apron_migrate, and local/CI migrations run as the apron superuser. Same
    # follow-up grant 0200_import_tables_app_grants.py added for import_run.
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON evidence TO apron_app;
                GRANT SELECT, INSERT, UPDATE, DELETE ON evidence_link TO apron_app;
            END IF;
        END
        $$;
        """
    )

    # No FK can enforce "on delete restrict" across evidence.source_id, since it
    # is a polymorphic reference into five different tables. This trigger is the
    # database-level substitute: TG_TABLE_NAME equals the matching source_type
    # value on every one of the five tables it is installed on below, so one
    # function covers all of them.
    #
    # The function body's "FROM evidence" is plain text inside a dollar-quoted
    # string, but app/db/guard.py's statement guard matches table names by
    # regex over the raw SQL, not by parsing -- it cannot tell that apart from
    # a real query. ALLOW_UNSCOPED=1 is the same bypass every other migration
    # that touches a tenant table by name uses (see 20260913_0188_site.py).
    previous_allow_unscoped = os.environ.get("ALLOW_UNSCOPED")
    os.environ["ALLOW_UNSCOPED"] = "1"
    try:
        op.execute(
            """
            CREATE OR REPLACE FUNCTION evidence_source_delete_guard()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF EXISTS (
                    SELECT 1 FROM evidence
                    WHERE source_type = TG_TABLE_NAME
                      AND source_id = OLD.id
                      AND tenant_id = OLD.tenant_id
                ) THEN
                    RAISE EXCEPTION
                        'evidence_attached: % % has evidence attached and cannot be deleted',
                        TG_TABLE_NAME, OLD.id;
                END IF;
                RETURN OLD;
            END;
            $$;
            """
        )
    finally:
        if previous_allow_unscoped is None:
            os.environ.pop("ALLOW_UNSCOPED", None)
        else:
            os.environ["ALLOW_UNSCOPED"] = previous_allow_unscoped
    for table in _EVIDENCE_SOURCE_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER {table}_evidence_delete_guard
            BEFORE DELETE ON "{table}"
            FOR EACH ROW EXECUTE FUNCTION evidence_source_delete_guard()
            """
        )


def downgrade() -> None:
    for table in _EVIDENCE_SOURCE_TABLES:
        op.execute(f'DROP TRIGGER IF EXISTS {table}_evidence_delete_guard ON "{table}"')
    op.execute("DROP FUNCTION IF EXISTS evidence_source_delete_guard()")

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'apron_app') THEN
                REVOKE SELECT, INSERT, UPDATE, DELETE ON evidence_link FROM apron_app;
                REVOKE SELECT, INSERT, UPDATE, DELETE ON evidence FROM apron_app;
            END IF;
        END
        $$;
        """
    )

    disable_tenant_rls(op, "evidence_link")
    op.drop_index("ix_evidence_link_tenant_subject", table_name="evidence_link")
    op.drop_index("ix_evidence_link_tenant_id", table_name="evidence_link")
    op.drop_table("evidence_link")

    disable_tenant_rls(op, "evidence")
    op.drop_index("ix_evidence_tenant_source", table_name="evidence")
    op.drop_index("ix_evidence_tenant_id", table_name="evidence")
    op.drop_table("evidence")
