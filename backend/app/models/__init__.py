from typing import get_args
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.schemas.contracts import Role, State, Status

metadata = sa.MetaData(schema="dealpilot")
money = sa.Numeric(14, 2)
timestamp = sa.DateTime(timezone=True)


def ident():
    return sa.Column("id", sa.Text, primary_key=True, default=lambda: str(uuid4()))


def created():
    return sa.Column(
        "created_at", timestamp, nullable=False, server_default=sa.func.now()
    )


def choice(name, options, default=None):
    return sa.Column(
        name,
        sa.Enum(*options, native_enum=False, create_constraint=True),
        nullable=False,
        server_default=default,
    )


def scoped(name, *columns):
    return sa.Table(
        name,
        metadata,
        sa.Column(
            "workspace_id", sa.Text, sa.ForeignKey("workspaces.id"), primary_key=True
        ),
        ident(),
        created(),
        *columns,
    )


def reference(column, table):
    return sa.ForeignKeyConstraint(
        ["workspace_id", column], [f"{table}.workspace_id", f"{table}.id"]
    )


def per_deal(name, *columns):
    return scoped(
        name,
        sa.Column("deal_id", sa.Text, nullable=False),
        reference("deal_id", "deals"),
        *columns,
    )


workspaces = sa.Table(
    "workspaces",
    metadata,
    ident(),
    created(),
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("is_demo", sa.Boolean, nullable=False, server_default=sa.true()),
)

users = scoped("users", sa.Column("name", sa.Text, nullable=False))
brands = scoped(
    "brands", sa.Column("name", sa.Text, nullable=False), sa.Column("policy", JSONB)
)
creators = scoped(
    "creators",
    sa.Column("name", sa.Text, nullable=False),
    sa.Column("niche", sa.Text),
    sa.Column("platforms", JSONB),
    sa.Column("audience", JSONB),
    sa.Column("engagement", sa.Numeric(7, 6)),
    sa.Column("rate", money),
    sa.Column("minimum_net", money),
    sa.Column("currency", sa.String(3)),
    sa.Column("preferences", JSONB),
    sa.Column("availability", JSONB),
    sa.Column("exclusivity", JSONB),
    sa.CheckConstraint("minimum_net >= 0 AND rate >= 0"),
    sa.CheckConstraint(
        "(minimum_net IS NULL AND rate IS NULL) OR currency IS NOT NULL"
    ),
)
deals = scoped(
    "deals",
    sa.Column("brand_id", sa.Text),
    reference("brand_id", "brands"),
    sa.Column("creator_id", sa.Text),
    reference("creator_id", "creators"),
    sa.Column("campaign_terms", JSONB),
    sa.Column("provenance", JSONB),
    sa.Column("budget", money),
    sa.Column("currency", sa.String(3)),
    choice("state", get_args(State), "RECEIVED"),
    sa.Column("state_version", sa.Integer, nullable=False, server_default="1"),
    sa.Column("last_activity", timestamp, nullable=False, server_default=sa.func.now()),
    sa.Column("stalled_at", timestamp),
    sa.Column("recovery", JSONB),
    sa.CheckConstraint("budget >= 0 AND state_version > 0"),
    sa.Index("ix_deals_activity", "workspace_id", "state", "last_activity"),
    sa.Index("ix_deals_creator", "workspace_id", "creator_id"),
    sa.Index("ix_deals_brand", "workspace_id", "brand_id"),
)
messages = per_deal(
    "messages",
    sa.Column("event_id", sa.Text, nullable=False),
    choice("sender_role", get_args(Role)),
    choice("direction", ["incoming", "outgoing"]),
    sa.Column("content", sa.Text, nullable=False),
    sa.Column("subject", sa.Text),
    sa.Column("sender", sa.Text),
    sa.Column("occurred_at", timestamp, nullable=False),
    sa.Column("simulated", sa.Boolean, nullable=False, server_default=sa.true()),
    sa.UniqueConstraint("workspace_id", "event_id"),
    sa.Index("ix_messages_history", "workspace_id", "deal_id", "occurred_at"),
)
offers = per_deal(
    "offers",
    sa.Column("version", sa.Integer, nullable=False),
    choice("status", ["proposed", "confirmed", "rejected", "superseded"]),
    sa.Column("amount", money, nullable=False),
    sa.Column("currency", sa.String(3), nullable=False),
    sa.Column("terms", JSONB),
    sa.CheckConstraint("amount >= 0 AND version > 0"),
    sa.UniqueConstraint("workspace_id", "deal_id", "version"),
)
pending_actions = per_deal(
    "pending_actions",
    sa.Column("action", sa.Text, nullable=False),
    sa.Column("proposal", JSONB, nullable=False),
    sa.Column("draft", sa.Text, nullable=False),
    choice("status", ["pending", "approved", "rejected", "stale"], "pending"),
    sa.Column("deal_version", sa.Integer, nullable=False),
    sa.CheckConstraint("deal_version > 0"),
    sa.Column("reviewer_id", sa.Text),
    reference("reviewer_id", "users"),
    sa.Column("reviewed_at", timestamp),
    sa.Column("review_notes", sa.Text),
    sa.Index("ix_actions_deal", "workspace_id", "deal_id", "status"),
)
jobs = per_deal(
    "jobs",
    sa.Column("task", sa.Text, nullable=False),
    sa.Column("payload", JSONB),
    choice("status", get_args(Status), "queued"),
    sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
    sa.Column("available_at", timestamp, nullable=False, server_default=sa.func.now()),
    sa.Column("lease_until", timestamp),
    sa.Column("error_code", sa.Text),
    sa.Column("idempotency_key", sa.Text, nullable=False),
    sa.CheckConstraint("attempts >= 0"),
    sa.UniqueConstraint("workspace_id", "idempotency_key"),
    sa.Index("ix_jobs_due", "status", "available_at", "lease_until"),
    sa.Index("ix_jobs_deal", "workspace_id", "deal_id"),
)
agent_runs = per_deal(
    "agent_runs",
    sa.Column("task", sa.Text, nullable=False),
    sa.Column("model", sa.Text),
    sa.Column("provider", sa.Text),
    sa.Column("latency_ms", sa.Integer),
    sa.Column("input_tokens", sa.Integer),
    sa.Column("output_tokens", sa.Integer),
    sa.Column("tools", JSONB),
    sa.Column("outcome", sa.Text, nullable=False),
    sa.Column("error_code", sa.Text),
    sa.Column("summary", sa.Text),
    sa.Index("ix_runs_deal", "workspace_id", "deal_id"),
)
