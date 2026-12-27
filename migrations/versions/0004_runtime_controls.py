"""Durable workspace usage budgets and emergency pause.

Revision ID: 0004_runtime_controls
Revises: 0003_local_policy
"""
from alembic import op
import sqlalchemy as sa
revision = "0004_runtime_controls"
down_revision = "0003_local_policy"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("runtime_controls",
        sa.Column("workspace_id",sa.String(36),sa.ForeignKey("workspaces.id"),primary_key=True),
        sa.Column("version",sa.Integer(),nullable=False,server_default="1"),
        sa.Column("epoch",sa.Integer(),nullable=False,server_default="1"),
        sa.Column("paused",sa.Boolean(),nullable=False,server_default=sa.false()),
        sa.Column("action_limit",sa.Integer(),nullable=False,server_default="120"),
        sa.Column("chat_limit",sa.Integer(),nullable=False,server_default="10"),
        sa.Column("window_start",sa.BigInteger(),nullable=False,server_default="0"),
        sa.Column("actions_used",sa.Integer(),nullable=False,server_default="0"),
        sa.Column("chats_used",sa.Integer(),nullable=False,server_default="0"))
    op.add_column("requests",sa.Column("runtime_epoch",sa.Integer(),nullable=False,server_default="1"))
    op.execute(sa.text("INSERT INTO runtime_controls (workspace_id) SELECT id FROM workspaces"))

def downgrade():
    raise RuntimeError("Downgrade is unsupported. Preserve a backup and use the matching release.")
