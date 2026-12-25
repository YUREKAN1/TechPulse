"""Allow explicit safe-retry recovery classification."""

import sqlalchemy as sa
from alembic import op

revision = "20261224_0003"
down_revision = "20261224_0002"
branch_labels = None
depends_on = None

_CHECK_NAME = "ck_background_jobs_recovery_disposition_valid"
_OLD_CHECK = "recovery_disposition IN ('none', 'reconcile', 'manual_intervention')"
_NEW_CHECK = "recovery_disposition IN ('none', 'reconcile', 'manual_intervention', 'safe_retry')"


def upgrade() -> None:
    with op.batch_alter_table("background_jobs") as batch_op:
        batch_op.drop_constraint(op.f(_CHECK_NAME), type_="check")
        batch_op.create_check_constraint(op.f(_CHECK_NAME), _NEW_CHECK)


def downgrade() -> None:
    connection = op.get_bind()
    safe_retry_count = connection.execute(
        sa.text("SELECT count(*) FROM background_jobs WHERE recovery_disposition = 'safe_retry'")
    ).scalar_one()
    if safe_retry_count:
        raise RuntimeError(
            "cannot downgrade recovery disposition constraint while "
            "BackgroundJob rows use safe_retry; reclassify or export them first"
        )

    with op.batch_alter_table("background_jobs") as batch_op:
        batch_op.drop_constraint(op.f(_CHECK_NAME), type_="check")
        batch_op.create_check_constraint(op.f(_CHECK_NAME), _OLD_CHECK)
