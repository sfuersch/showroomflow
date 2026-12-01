"""Keep a timestamp for every successful photo transfer."""

import sqlalchemy as sa
from alembic import op

revision = "0040_export_transfer_successes"
down_revision = "0039_orientation_provider"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "export_transfer_successes",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "export_run_id",
            sa.Uuid(),
            sa.ForeignKey("export_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_export_transfer_successes_export_run_id", "export_transfer_successes", ["export_run_id"]
    )
    op.execute(
        "INSERT INTO export_transfer_successes (id, export_run_id, transferred_at) "
        "SELECT id, id, transferred_at FROM export_runs WHERE transferred_at IS NOT NULL"
    )


def downgrade() -> None:
    op.drop_table("export_transfer_successes")
