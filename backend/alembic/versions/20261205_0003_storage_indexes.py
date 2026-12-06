"""Add composite and partial indexes for query performance.

Creates indexes for notification_events filtering/sorting, active bundle_sets
lookup, compile_runs status queries, and auth_sessions expiration sweeps.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261205_0003"
down_revision = "20261001_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    dialect_name = op.get_bind().dialect.name
    active_predicate = (
        sa.text("is_active = TRUE") if dialect_name == "postgresql" else sa.text("is_active = 1")
    )

    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_notification_events_dir_recorded_id "
            "ON notification_events (direction, recorded_at DESC, id DESC)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_bundle_sets_is_active "
            f"ON bundle_sets (is_active) WHERE {active_predicate}"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_compile_runs_status_id "
            "ON compile_runs (status, id DESC)"
        )
    )
    op.execute(
        sa.text(
            "CREATE INDEX IF NOT EXISTS ix_auth_sessions_last_seen_at "
            "ON auth_sessions (last_seen_at)"
        )
    )


def downgrade() -> None:
    op.execute(sa.text("DROP INDEX IF EXISTS ix_auth_sessions_last_seen_at"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_compile_runs_status_id"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_bundle_sets_is_active"))
    op.execute(sa.text("DROP INDEX IF EXISTS ix_notification_events_dir_recorded_id"))
