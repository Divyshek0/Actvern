"""Versioned local workspace policies and credential epochs.

Revision ID: 0003_local_policy
Revises: 0002_agent_console
"""
from alembic import op
import sqlalchemy as sa
revision="0003_local_policy"
down_revision="0002_agent_console"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("workspace_policies",
        sa.Column("workspace_id",sa.String(36),sa.ForeignKey("workspaces.id"),primary_key=True),
        sa.Column("version",sa.Integer(),nullable=False),
        sa.Column("rules",sa.Text(),nullable=False),
        sa.Column("updated_at",sa.BigInteger(),nullable=False))
    op.create_table("policy_history",
        sa.Column("workspace_id",sa.String(36),sa.ForeignKey("workspaces.id"),primary_key=True),
        sa.Column("version",sa.Integer(),primary_key=True),
        sa.Column("rules",sa.Text(),nullable=False),
        sa.Column("actor",sa.String(36),nullable=False),
        sa.Column("created_at",sa.BigInteger(),nullable=False))
    op.add_column("agents",sa.Column("credential_epoch",sa.Integer(),nullable=False,server_default="1"))
    op.add_column("requests",sa.Column("credential_epoch",sa.Integer(),nullable=False,server_default="1"))
    op.execute(sa.text("INSERT INTO workspace_policies (workspace_id, version, rules, updated_at) SELECT id, 1, '{}', created_at FROM workspaces"))
    op.execute(sa.text("INSERT INTO policy_history (workspace_id, version, rules, actor, created_at) SELECT id, 1, '{}', 'migration', created_at FROM workspaces"))

def downgrade():
    raise RuntimeError("Downgrade is intentionally unsupported. Restore an authorized backup instead.")
