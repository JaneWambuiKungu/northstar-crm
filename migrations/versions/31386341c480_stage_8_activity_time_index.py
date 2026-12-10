"""Stage 8: index activity_log.completed_at.

The management activity feed and the "last N days" counts filter and sort
by completion time; without this index Postgres reads the whole table.

Revision ID: 31386341c480
Revises: 199d21b187d9
Create Date: 2026-12-10 14:32:59.469383

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '31386341c480'
down_revision = '199d21b187d9'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('activity_log', schema=None) as batch_op:
        batch_op.create_index('ix_activity_log_completed_at', ['completed_at'], unique=False)



def downgrade():
    with op.batch_alter_table('activity_log', schema=None) as batch_op:
        batch_op.drop_index('ix_activity_log_completed_at')

