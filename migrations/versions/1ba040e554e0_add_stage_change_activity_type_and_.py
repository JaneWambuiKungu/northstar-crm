"""add stage_change activity type and pending user role

Revision ID: 1ba040e554e0
Revises: 02d1a8975ffc
Create Date: 2026-11-17 12:51:06.342678

Alembic's autogenerate cannot diff Enum value additions (it only
introspects columns/constraints, not CHECK/ENUM content), so this
migration is hand-written. It adds:
  - ActivityType.STAGE_CHANGE  (Kanban drag-and-drop support, app/routes/opportunities.py:move_stage)
  - UserRole.PENDING           (safe default for a brand-new Entra login until
                                 an admin assigns a real role, app/routes/admin.py)

Postgres stores these as native ENUM types (CREATE TYPE ... AS ENUM),
so adding a value needs ALTER TYPE ... ADD VALUE, which Postgres will
not run inside the same transaction that uses the new value — hence
the autocommit_block(). SQLite has no native enum type (the column is
a plain VARCHAR with no enforced CHECK here), so there is nothing to
alter there; upgrade()/downgrade() are no-ops on that dialect.
"""
from alembic import op


# revision identifiers, used by Alembic.
revision = '1ba040e554e0'
down_revision = '02d1a8975ffc'
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE activitytype ADD VALUE IF NOT EXISTS 'STAGE_CHANGE'")
            op.execute("ALTER TYPE userrole ADD VALUE IF NOT EXISTS 'PENDING'")
    # sqlite: no native enum type, nothing to alter.


def downgrade():
    # Postgres does not support removing a value from an ENUM type without
    # rebuilding it (DROP TYPE / recreate), and nothing in this app writes
    # STAGE_CHANGE or PENDING rows that a downgrade would need to migrate
    # away from first. Treated as a no-op, matching the upgrade's sqlite path.
    pass
