"""foundation

Revision ID: 9481d18ff621
Revises:
Create Date: 2026-12-19 00:36:19.549102

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "9481d18ff621"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "is_demo", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="dealpilot",
    )
    op.create_table(
        "brands",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("policy", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_table(
        "creators",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("niche", sa.Text(), nullable=True),
        sa.Column("platforms", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("audience", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("engagement", sa.Numeric(precision=7, scale=6), nullable=True),
        sa.Column("rate", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("minimum_net", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column(
            "preferences", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "availability", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "exclusivity", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.CheckConstraint(
            "(minimum_net IS NULL AND rate IS NULL) OR currency IS NOT NULL"
        ),
        sa.CheckConstraint("minimum_net >= 0 AND rate >= 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_table(
        "users",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_table(
        "deals",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("brand_id", sa.Text(), nullable=True),
        sa.Column("creator_id", sa.Text(), nullable=True),
        sa.Column(
            "campaign_terms", postgresql.JSONB(astext_type=sa.Text()), nullable=True
        ),
        sa.Column("provenance", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("budget", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column(
            "state",
            sa.Enum(
                "RECEIVED",
                "QUALIFIED",
                "CREATOR_MATCHED",
                "PENDING_APPROVAL",
                "AWAITING_CREATOR",
                "NEGOTIATING",
                "CONFIRMED",
                "COMPLETED",
                "REJECTED",
                "CLOSED",
                "LOST",
                "AWAITING_BRAND",
                "CLARIFICATION_REQUIRED",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="RECEIVED",
            nullable=False,
        ),
        sa.Column("state_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "last_activity",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("stalled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint("budget >= 0 AND state_version > 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "brand_id"],
            ["dealpilot.brands.workspace_id", "dealpilot.brands.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "creator_id"],
            ["dealpilot.creators.workspace_id", "dealpilot.creators.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_index(
        "ix_deals_activity",
        "deals",
        ["workspace_id", "state", "last_activity"],
        unique=False,
        schema="dealpilot",
    )
    op.create_index(
        "ix_deals_brand",
        "deals",
        ["workspace_id", "brand_id"],
        unique=False,
        schema="dealpilot",
    )
    op.create_index(
        "ix_deals_creator",
        "deals",
        ["workspace_id", "creator_id"],
        unique=False,
        schema="dealpilot",
    )
    op.create_table(
        "agent_runs",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Text(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("provider", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("tools", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "deal_id"],
            ["dealpilot.deals.workspace_id", "dealpilot.deals.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_index(
        "ix_runs_deal",
        "agent_runs",
        ["workspace_id", "deal_id"],
        unique=False,
        schema="dealpilot",
    )
    op.create_table(
        "jobs",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Text(), nullable=False),
        sa.Column("task", sa.Text(), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "completed",
                "failed",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="queued",
            nullable=False,
        ),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error_code", sa.Text(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.CheckConstraint("attempts >= 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "deal_id"],
            ["dealpilot.deals.workspace_id", "dealpilot.deals.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "idempotency_key"),
        schema="dealpilot",
    )
    op.create_index(
        "ix_jobs_deal",
        "jobs",
        ["workspace_id", "deal_id"],
        unique=False,
        schema="dealpilot",
    )
    op.create_index(
        "ix_jobs_due",
        "jobs",
        ["status", "available_at", "lease_until"],
        unique=False,
        schema="dealpilot",
    )
    op.create_table(
        "messages",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Text(), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column(
            "sender_role",
            sa.Enum(
                "brand", "creator", "manager", native_enum=False, create_constraint=True
            ),
            nullable=False,
        ),
        sa.Column(
            "direction",
            sa.Enum("incoming", "outgoing", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=True),
        sa.Column("sender", sa.Text(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "simulated", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "deal_id"],
            ["dealpilot.deals.workspace_id", "dealpilot.deals.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "event_id"),
        schema="dealpilot",
    )
    op.create_index(
        "ix_messages_history",
        "messages",
        ["workspace_id", "deal_id", "occurred_at"],
        unique=False,
        schema="dealpilot",
    )
    op.create_table(
        "offers",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "proposed",
                "confirmed",
                "rejected",
                "superseded",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(precision=14, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("terms", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.CheckConstraint("amount >= 0 AND version > 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "deal_id"],
            ["dealpilot.deals.workspace_id", "dealpilot.deals.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        sa.UniqueConstraint("workspace_id", "deal_id", "version"),
        schema="dealpilot",
    )
    op.create_table(
        "pending_actions",
        sa.Column("workspace_id", sa.Text(), nullable=False),
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deal_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("proposal", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("draft", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "pending",
                "approved",
                "rejected",
                "stale",
                native_enum=False,
                create_constraint=True,
            ),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("deal_version", sa.Integer(), nullable=False),
        sa.Column("reviewer_id", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.CheckConstraint("deal_version > 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "deal_id"],
            ["dealpilot.deals.workspace_id", "dealpilot.deals.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "reviewer_id"],
            ["dealpilot.users.workspace_id", "dealpilot.users.id"],
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["dealpilot.workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id"),
        schema="dealpilot",
    )
    op.create_index(
        "ix_actions_deal",
        "pending_actions",
        ["workspace_id", "deal_id", "status"],
        unique=False,
        schema="dealpilot",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_actions_deal", table_name="pending_actions", schema="dealpilot")
    op.drop_table("pending_actions", schema="dealpilot")
    op.drop_table("offers", schema="dealpilot")
    op.drop_index("ix_messages_history", table_name="messages", schema="dealpilot")
    op.drop_table("messages", schema="dealpilot")
    op.drop_index("ix_jobs_due", table_name="jobs", schema="dealpilot")
    op.drop_index("ix_jobs_deal", table_name="jobs", schema="dealpilot")
    op.drop_table("jobs", schema="dealpilot")
    op.drop_index("ix_runs_deal", table_name="agent_runs", schema="dealpilot")
    op.drop_table("agent_runs", schema="dealpilot")
    op.drop_index("ix_deals_creator", table_name="deals", schema="dealpilot")
    op.drop_index("ix_deals_brand", table_name="deals", schema="dealpilot")
    op.drop_index("ix_deals_activity", table_name="deals", schema="dealpilot")
    op.drop_table("deals", schema="dealpilot")
    op.drop_table("users", schema="dealpilot")
    op.drop_table("creators", schema="dealpilot")
    op.drop_table("brands", schema="dealpilot")
    op.drop_table("workspaces", schema="dealpilot")
