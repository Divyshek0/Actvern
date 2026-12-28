"""Portable SQLAlchemy Core storage for the isolated workspace demo."""
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import (
    BigInteger, Boolean, Column, ForeignKey, ForeignKeyConstraint, Index,
    Integer, MetaData, String, Table, Text, UniqueConstraint, create_engine, event, inspect, false as sa_false
)

SCHEMA_REVISION = "0005_policy_cases"
metadata = MetaData()
workspaces = Table(
    "workspaces", metadata,
    Column("id", String(36), primary_key=True), Column("name", String(80), nullable=False),
    Column("created_at", BigInteger, nullable=False),
)
runtime_controls = Table(
    "runtime_controls", metadata,
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), primary_key=True),
    Column("version", Integer, nullable=False, server_default="1"),
    Column("epoch", Integer, nullable=False, server_default="1"),
    Column("paused", Boolean, nullable=False, server_default=sa_false()),
    Column("action_limit", Integer, nullable=False, server_default="120"),
    Column("chat_limit", Integer, nullable=False, server_default="10"),
    Column("window_start", BigInteger, nullable=False, server_default="0"),
    Column("actions_used", Integer, nullable=False, server_default="0"),
    Column("chats_used", Integer, nullable=False, server_default="0"),
)
workspace_policies=Table(
    "workspace_policies",metadata,
    Column("workspace_id",String(36),ForeignKey("workspaces.id"),primary_key=True),
    Column("version",Integer,nullable=False),
    Column("update_status",String(8)), Column("rules",Text,nullable=False),Column("updated_at",BigInteger,nullable=False),
)
policy_cases=Table(
    "policy_cases", metadata,
    Column("workspace_id",String(36),primary_key=True),
    Column("request_id",String(36),primary_key=True),
    Column("granted",Boolean,nullable=False),
    Column("expected",String(24),nullable=False),
    ForeignKeyConstraint(["workspace_id","request_id"],["requests.workspace_id","requests.id"],name="fk_case_request"),
)
policy_history=Table(
    "policy_history",metadata,
    Column("workspace_id",String(36),ForeignKey("workspaces.id"),primary_key=True),
    Column("version",Integer,primary_key=True),
    Column("update_status",String(8)), Column("rules",Text,nullable=False),Column("actor",String(36),nullable=False),
    Column("created_at",BigInteger,nullable=False),
)
oidc_memberships = Table(
    "oidc_memberships", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False, index=True),
    Column("issuer", String(500), nullable=False), Column("subject", String(255), nullable=False),
    Column("active", Boolean, nullable=False),
    UniqueConstraint("workspace_id", "issuer", "subject", name="uq_oidc_workspace_identity"),
)
administrators = Table(
    "administrators", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False, index=True),
    Column("token_hash", String(64), unique=True, nullable=False),
    Column("expires_at", BigInteger, nullable=False),
    Column("active", Boolean, nullable=False),
    Column("oidc_membership_id", String(36), ForeignKey("oidc_memberships.id",name="fk_admin_oidc_membership"), nullable=True),
)
agents = Table(
    "agents", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False, index=True),
    Column("name", String(80), nullable=False),
    Column("token_hash", String(64), unique=True, nullable=False),
    Column("grants", Text, nullable=False),
    Column("credential_epoch", Integer, nullable=False, server_default="1"),
    Column("expires_at", BigInteger, nullable=False),
    Column("active", Boolean, nullable=False),
    UniqueConstraint("workspace_id", "id", name="uq_agent_workspace_id"),
)
customers = Table(
    "customers", metadata,
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), primary_key=True),
    Column("id", String(36), primary_key=True),
    Column("name", String(120), nullable=False), Column("status", String(16), nullable=False),
)
requests = Table(
    "requests", metadata,
    Column("id", String(36), primary_key=True),
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False),
    Column("agent_id", String(36), nullable=False),
    Column("request_key", String(100), nullable=False),
    Column("credential_epoch", Integer, nullable=False, server_default="1"),
    Column("runtime_epoch", Integer, nullable=False, server_default="1"),
    Column("action", String(32), nullable=False), Column("customer_id", String(36), nullable=True),
    Column("tool_args", Text),
    Column("next_status", String(16)),
    Column("status", String(24), nullable=False), Column("decision", String(24), nullable=False),
    Column("policy_version", String(40), nullable=False),
    Column("result", Text), Column("created_at", BigInteger, nullable=False),
    Column("approval_expires_at", BigInteger),
    ForeignKeyConstraint(["workspace_id", "agent_id"], ["agents.workspace_id", "agents.id"], name="fk_request_scoped_agent"),
    ForeignKeyConstraint(["workspace_id", "customer_id"], ["customers.workspace_id", "customers.id"], name="fk_request_scoped_customer"),
    UniqueConstraint("workspace_id", "agent_id", "request_key", name="uq_scoped_request_key"),
    UniqueConstraint("workspace_id", "id", name="uq_request_workspace_id"),
    Index("ix_request_workspace_created", "workspace_id", "created_at"),
)
audit_events = Table(
    "audit_events", metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("workspace_id", String(36), ForeignKey("workspaces.id"), nullable=False),
    Column("request_id", String(36)), Column("event", String(48), nullable=False),
    Column("actor", String(36), nullable=False), Column("details", Text, nullable=False),
    Column("created_at", BigInteger, nullable=False),
    ForeignKeyConstraint(["workspace_id","request_id"],["requests.workspace_id","requests.id"],name="fk_audit_scoped_request"),
    Index("ix_audit_workspace_seq", "workspace_id", "seq"),
)

def database_url(value: str) -> str:
    if "://" in value:
        if value.startswith("postgresql://"):
            return value.replace("postgresql://", "postgresql+psycopg://", 1)
        return value
    path = Path(value).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + str(path)

def make_engine(value):
    url = database_url(str(value))
    engine = create_engine(url, pool_pre_ping=True,
                           connect_args={"timeout": 10} if url.startswith("sqlite:") else {})
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enforce_foreign_keys(dbapi_connection, _):
            dbapi_connection.execute("PRAGMA foreign_keys=ON")
    return engine

class Store:
    def __init__(self, path, initialize=True):
        self.engine = make_engine(path)
        schema=inspect(self.engine)
        if schema.has_table("agents") and "workspace_id" not in {c["name"] for c in schema.get_columns("agents")}:
            self.engine.dispose()
            raise RuntimeError("Legacy v1 demo database detected; use a new v2 database. No existing data was changed.")
        if initialize and schema.has_table("alembic_version"):
            with self.engine.connect() as con:
                revisions = con.exec_driver_sql("SELECT version_num FROM alembic_version").scalars().all()
            if revisions != [SCHEMA_REVISION] or not set(metadata.tables).issubset(schema.get_table_names()):
                self.engine.dispose()
                raise RuntimeError("Incomplete or incompatible migration. Check the backup and Alembic revision.")
        if initialize and schema.has_table("requests") and "tool_args" not in {c["name"] for c in schema.get_columns("requests")}:
            self.engine.dispose()
            raise RuntimeError("Older demo schema detected. Use a fresh v3 SQLite file or apply the documented migration on PostgreSQL.")
        if initialize and schema.has_table("requests") and "credential_epoch" not in {c["name"] for c in schema.get_columns("requests")}:
            self.engine.dispose()
            raise RuntimeError("Older local database detected. Apply the documented Alembic upgrade before starting.")
        if initialize and schema.has_table("requests") and ("runtime_epoch" not in {c["name"] for c in schema.get_columns("requests")} or not schema.has_table("runtime_controls")):
            self.engine.dispose()
            raise RuntimeError("Older local database detected. Back up and apply Alembic upgrade before starting.")
        if initialize and schema.has_table("workspace_policies") and "update_status" not in {c["name"] for c in schema.get_columns("workspace_policies")}:
            self.engine.dispose()
            raise RuntimeError("Back up and apply Alembic upgrade before starting.")
        if initialize:
            metadata.create_all(self.engine)

    @contextmanager
    def transaction(self):
        # SQLite deliberately serializes writes/decisions; PostgreSQL uses row locks.
        with self.engine.connect() as con:
            if self.engine.dialect.name == "sqlite":
                con.exec_driver_sql("BEGIN IMMEDIATE")
            else:
                con.begin()
            try:
                yield con
                con.commit()
            except BaseException:
                con.rollback()
                raise

    def close(self):
        self.engine.dispose()
