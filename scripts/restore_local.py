"""Restore a verified Actvern snapshot to a NEW file, never over live data."""
import argparse
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from scripts.backup_local import backup
from app.store import SCHEMA_REVISION, make_engine
from app.compatibility import validate_saved
from app.main import Action

def restore(source: Path, destination: Path):
    if not source.is_file():
        raise ValueError("Snapshot is missing")
    if destination.exists():
        raise FileExistsError("Refusing to overwrite an existing recovery destination")
    # Validate the copied snapshot, not a changing source; publish only after
    # revoking restored credentials and atomically committing recovery changes.
    with tempfile.TemporaryDirectory(prefix="actvern-recovery-") as directory:
        staging = Path(directory) / "recovery.sqlite3"
        backup(source, staging)
        with closing(sqlite3.connect(staging)) as con:
            con.execute("PRAGMA foreign_keys=ON")
            if con.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Snapshot integrity check failed")
            if con.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError("Snapshot contains broken relationships")
            tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"workspaces", "agents", "administrators", "oidc_memberships", "requests", "audit_events", "alembic_version", "runtime_controls", "policy_cases", "workspace_policies", "policy_history"} <= tables:
                raise ValueError("Not a versioned Actvern database")
            revisions = con.execute("SELECT version_num FROM alembic_version").fetchall()
            if len(revisions) != 1 or revisions[0][0] != SCHEMA_REVISION:
                raise ValueError("Snapshot schema does not match this release")
            with con:
                con.execute("UPDATE runtime_controls SET paused=1, epoch=epoch+1, version=version+1")
                con.execute("UPDATE agents SET active=0, credential_epoch=credential_epoch+1")
                con.execute("UPDATE administrators SET active=0")
                con.execute("UPDATE oidc_memberships SET active=0")
                con.execute("UPDATE requests SET status='denied', result=NULL WHERE status='pending'")
                con.execute("""INSERT INTO audit_events (workspace_id, request_id, event, actor, details, created_at)
                               SELECT id, NULL, 'workspace.snapshot_recovered', 'offline-recovery', ?, ? FROM workspaces""",
                            (json.dumps({"credentials_revoked":True,"pending_requests_denied":True}),int(time.time())))
        engine = make_engine(staging)
        try:
            with engine.connect() as connection:
                validate_saved(connection, Action)
        finally:
            engine.dispose()
        return backup(staging, destination)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    print("Verified recovery copy:", restore(args.source, args.destination))
