"""create waitlist_entries

Revision ID: 0001
Revises:
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "waitlist_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "location",
            sa.Enum(
                "cerritos",
                "gardena",
                name="location",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(20), nullable=False),
        sa.Column("party_size", sa.Integer(), nullable=False),
        sa.Column("quoted_wait_minutes", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "waiting",
                "seated",
                "cancelled",
                "no_show",
                name="waitlist_status",
                native_enum=False,
                create_constraint=True,
                length=20,
            ),
            nullable=False,
        ),
        sa.Column("cancel_token", sa.String(64), nullable=False),
        sa.Column("arrived_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("cancel_token", name="uq_waitlist_cancel_token"),
    )
    op.create_index(
        "ix_waitlist_location_status_arrived",
        "waitlist_entries",
        ["location", "status", "arrived_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_waitlist_location_status_arrived", table_name="waitlist_entries")
    op.drop_table("waitlist_entries")
