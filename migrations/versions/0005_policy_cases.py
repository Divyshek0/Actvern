"""Save scoped replay cases and optional customer update restrictions."""
from alembic import op
import sqlalchemy as sa

revision = "0005_policy_cases"
down_revision = "0004_runtime_controls"


def upgrade():
    for table in ("workspace_policies", "policy_history"):
        op.add_column(table, sa.Column("update_status", sa.String(8)))
    op.create_table(
        "policy_cases",
        sa.Column("workspace_id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), primary_key=True),
        sa.Column("granted", sa.Boolean(), nullable=False),
        sa.Column("expected", sa.String(24), nullable=False),
        sa.ForeignKeyConstraint(["workspace_id", "request_id"],
                                ["requests.workspace_id", "requests.id"], name="fk_case_request"),
    )


def downgrade():
    op.drop_table("policy_cases")
    for table in ("workspace_policies", "policy_history"):
        op.drop_column(table, "update_status")
