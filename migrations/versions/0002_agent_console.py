"""Agent console tools and OIDC membership

Revision ID: 0002_agent_console
Revises: 0001_workspace
"""
from alembic import op
import sqlalchemy as sa

revision="0002_agent_console"
down_revision="0001_workspace"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("oidc_memberships",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("workspace_id",sa.String(36),sa.ForeignKey("workspaces.id"),nullable=False),
        sa.Column("issuer",sa.String(500),nullable=False),
        sa.Column("subject",sa.String(255),nullable=False),
        sa.Column("active",sa.Boolean(),nullable=False),
        sa.UniqueConstraint("workspace_id","issuer","subject",name="uq_oidc_workspace_identity"))
    op.create_index("ix_oidc_memberships_workspace_id","oidc_memberships",["workspace_id"])
    with op.batch_alter_table("administrators") as batch:
        batch.add_column(sa.Column("oidc_membership_id",sa.String(36),nullable=True))
        batch.create_foreign_key("fk_admin_oidc_membership","oidc_memberships",["oidc_membership_id"],["id"])
    with op.batch_alter_table("requests") as batch:
        batch.alter_column("customer_id",existing_type=sa.String(36),nullable=True)
        batch.add_column(sa.Column("tool_args",sa.Text(),nullable=True))

def downgrade():
    # Disallow downgrade because v3 tool requests can have no customer ID.
    raise RuntimeError("Downgrade is not supported; restore an authorized backup instead.")
